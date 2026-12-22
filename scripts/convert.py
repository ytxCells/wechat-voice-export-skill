#!/usr/bin/env python3
"""批量把微信 SILK 语音转为 MP3。

依赖: pip install pilk lameenc
    - pilk:     SILK v3 -> PCM (s16le)，原生支持微信 \\x02 头
    - lameenc:  PCM -> MP3，macOS 有预编译 wheel，无需 ffmpeg

用法:
    python3 convert.py --manifest <清单.json> --out <输出目录> [选项]
    python3 convert.py --input <文件或目录> --out <输出目录> [选项]

选项:
    --bitrate 128        MP3 比特率，默认 128
    --sample-rate 24000  PCM 采样率，默认 24000（微信语音标准）
    --workers N          并发线程数，默认 4（1 = 串行）
    --overwrite          覆盖已存在的目标文件（默认跳过，保证幂等）
    --name date|orig     命名规则快捷方式：date=日期_序号（默认），orig=保留原名
    --name-template TPL  自定义命名模板，优先级高于 --name，占位符见下
    --retry-failed       配合 --state 使用，重试上次失败的条目
    --state PATH         状态文件路径，默认 <输出目录>/.wxstate.json
    --no-state           禁用状态文件（不记录断点续转状态）
    --report PATH        转换结果 JSON 报告路径

命名模板占位符:
    {date}     源 mtime 日期 YYYYMMDD
    {time}     源 mtime 时间 HHMMSS
    {index}    三位序号 001, 002, ...
    {orig}     原文件名（不含扩展名）
    {hash8}    源文件 MD5 前 8 位
    {duration} 时长秒（转换后才有值，仅用于报告，不建议放文件名）
非法字符 / \\ : * ? " < > | 会被替换为下划线。

状态文件 .wxstate.json 记录每条源文件（按 MD5）的状态：
    - done：已完成，重跑自动跳过
    - failed：失败，默认跳过；加 --retry-failed 可重试
    - duplicate：内容重复（同 MD5），自动跳过
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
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


ILLEGAL_CHARS = re.compile(r'[/\\:*?"<>|]')
TEMPLATE_PLACEHOLDERS = re.compile(r"\{(date|time|index|orig|hash8)\}")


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
    """计算文件 MD5，用于去重与断点续转标识。"""
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def parse_mtime(record):
    """解析记录中的 mtime，失败返回 None。"""
    try:
        return datetime.fromisoformat(record.get("mtime", ""))
    except (ValueError, TypeError):
        return None


def build_name(record, index, rule, template, src_hash):
    """根据 --name 或 --name-template 生成输出文件名（含 .mp3）。"""
    dt = parse_mtime(record)
    date_part = dt.strftime("%Y%m%d") if dt else "unknown"
    time_part = dt.strftime("%H%M%S") if dt else "000000"
    date_full = dt.strftime("%Y%m%d_%H%M%S") if dt else "unknown"

    if template:
        values = {
            "date": date_part,
            "time": time_part,
            "index": f"{index:03d}",
            "orig": os.path.splitext(record.get("name", ""))[0],
            "hash8": src_hash[:8],
        }
        stem = TEMPLATE_PLACEHOLDERS.sub(lambda m: values[m.group(1)], template)
    elif rule == "orig":
        stem = os.path.splitext(record.get("name", ""))[0]
    else:  # date 快捷方式：保持旧格式 YYYYMMDD_HHMMSS_001
        stem = f"{date_full}_{index:03d}"

    stem = ILLEGAL_CHARS.sub("_", stem).strip().strip(".")
    if not stem:
        stem = f"voice_{index:03d}"
    return f"{stem}.mp3"


def error_type(exc):
    """把异常归类，供报告分组统计。"""
    name = type(exc).__name__
    msg = str(exc)
    if "pilk" in name.lower() or "silk" in msg.lower() or "decode" in name.lower():
        return "decode"
    if "lame" in name.lower() or "encode" in name.lower():
        return "encode"
    if isinstance(exc, OSError):
        return "io"
    return "other"


def convert_one(record, out_dir, bitrate, sample_rate, overwrite, rule, template, index, src_hash):
    """转换单条，返回 (状态, 结果字典)。"""
    src = record["source"]
    name = build_name(record, index, rule, template, src_hash)
    dst = os.path.join(out_dir, name)

    if not overwrite and os.path.exists(dst):
        return "skipped", {"source": src, "target": dst, "reason": "目标已存在"}

    tmp_pcm = dst + ".pcm.tmp"
    started = time.monotonic()
    try:
        duration = decode_silk_to_pcm(src, tmp_pcm, sample_rate)
        encode_pcm_to_mp3(tmp_pcm, dst, bitrate, sample_rate)
        return "ok", {
            "source": src,
            "target": dst,
            "name": name,
            "duration_ms": duration,
            "size": os.path.getsize(dst),
            "md5": src_hash,
            "elapsed_s": round(time.monotonic() - started, 3),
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
            "error_type": error_type(exc),
            "md5": src_hash,
            "elapsed_s": round(time.monotonic() - started, 3),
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


def load_state(path):
    """读取断点续转状态文件，异常时返回空状态。"""
    if not path or not os.path.isfile(path):
        return {"version": 1, "entries": {}}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data.get("entries"), dict):
            raise ValueError("entries 字段格式错误")
        return data
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"警告：状态文件读取失败（{exc}），将忽略旧状态", file=sys.stderr)
        return {"version": 1, "entries": {}}


def save_state(path, out_dir, entries):
    """原子写入状态文件。"""
    if not path:
        return
    payload = {
        "version": 1,
        "out_dir": os.path.abspath(out_dir),
        "updated_at": datetime.now().isoformat(),
        "entries": entries,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser(description="微信 SILK 语音批量转 MP3")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--manifest", help="scan_voices.py 生成的 JSON 清单")
    group.add_argument("--input", help="单个语音文件或目录")
    parser.add_argument("--out", required=True, help="输出目录")
    parser.add_argument("--bitrate", type=int, default=128)
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--workers", type=int, default=4, help="并发线程数，默认 4")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--name", choices=["date", "orig"], default="date")
    parser.add_argument("--name-template", help="自定义命名模板，占位符见模块文档")
    parser.add_argument("--retry-failed", action="store_true", help="重试状态文件中失败的条目")
    parser.add_argument("--state", help="状态文件路径，默认 <out>/.wxstate.json")
    parser.add_argument("--no-state", action="store_true", help="禁用状态文件")
    parser.add_argument("--report", help="转换结果 JSON 报告路径")
    args = parser.parse_args()

    if args.workers < 1:
        print("错误：--workers 必须 >= 1", file=sys.stderr)
        sys.exit(1)

    os.makedirs(args.out, exist_ok=True)
    state_path = None if args.no_state else (args.state or os.path.join(args.out, ".wxstate.json"))
    state = load_state(state_path)
    entries = state.get("entries", {})

    started_all = time.monotonic()
    records = load_records(args)
    if not records:
        print("未发现可转换的 SILK 语音文件", file=sys.stderr)
        sys.exit(1)

    # 预计算 MD5（用于去重与状态标识），并分类
    results = {"ok": [], "failed": [], "skipped": [], "duplicate": []}
    pending = []
    seen_hashes = {}
    for i, record in enumerate(records, 1):
        src = record["source"]
        try:
            src_hash = file_hash(src)
        except OSError as exc:
            results["failed"].append({
                "source": src, "target": "", "reason": f"OSError: {exc}",
                "error_type": "io", "elapsed_s": 0,
            })
            continue

        # 本次运行内内容去重（不覆盖已完成的 done 状态）
        if src_hash in seen_hashes:
            results["duplicate"].append({
                "source": src, "duplicate_of": seen_hashes[src_hash], "md5": src_hash,
            })
            if src_hash not in entries or entries[src_hash].get("status") != "done":
                entries[src_hash] = {
                    "source": src, "status": "duplicate", "duplicate_of": seen_hashes[src_hash],
                }
            continue
        seen_hashes[src_hash] = src

        # 断点续转：已完成且产物仍存在的跳过；产物丢失则重新转换
        prev = entries.get(src_hash)
        if prev and prev.get("status") == "done":
            prev_target = prev.get("target", "")
            if prev_target and os.path.exists(prev_target):
                results["skipped"].append({
                    "source": src, "target": prev_target, "reason": "已完成（状态记录）",
                })
                continue
        if prev and prev.get("status") == "failed" and not args.retry_failed:
            results["skipped"].append({
                "source": src, "target": prev.get("target", ""), "reason": "上次失败（加 --retry-failed 重试）",
            })
            continue

        pending.append((i, record, src_hash))

    # 并发转换
    total_pending = len(pending)
    if total_pending:
        print(f"待转换 {total_pending} 条，并发 {args.workers} 线程")
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {
                executor.submit(
                    convert_one, record, args.out, args.bitrate, args.sample_rate,
                    args.overwrite, args.name, args.name_template, index, src_hash,
                ): (index, record, src_hash)
                for index, record, src_hash in pending
            }
            for done_count, future in enumerate(as_completed(futures), 1):
                index, record, src_hash = futures[future]
                status, item = future.result()
                results[status].append(item)
                pct = done_count * 100 // total_pending
                print(f"[{done_count}/{total_pending} {pct}%] {status}: {record['source']}")

                if state_path:
                    if status == "ok":
                        entries[src_hash] = {
                            "source": record["source"],
                            "target": item["target"], "status": "done",
                            "duration_ms": item["duration_ms"], "size": item["size"],
                        }
                    elif status == "failed":
                        entries[src_hash] = {
                            "source": record["source"], "target": item["target"],
                            "status": "failed", "reason": item["reason"],
                        }
                    else:  # skipped
                        entries[src_hash] = {
                            "source": record["source"], "target": item["target"],
                            "status": "done", "reason": item.get("reason"),
                        }

    elapsed_all = round(time.monotonic() - started_all, 2)
    summary = {
        "total": len(records),
        "ok": len(results["ok"]),
        "failed": len(results["failed"]),
        "skipped": len(results["skipped"]),
        "duplicate": len(results["duplicate"]),
        "out_dir": os.path.abspath(args.out),
        "elapsed_s": elapsed_all,
        "name_rule": args.name_template or args.name,
        "workers": args.workers,
        "results": results,
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)

    save_state(state_path, args.out, entries)

    print(
        f"\n完成：成功 {summary['ok']}，失败 {summary['failed']}，"
        f"跳过 {summary['skipped']}，重复 {summary['duplicate']}，耗时 {elapsed_all}s"
    )
    if args.report:
        print(f"报告：{args.report}")
    if state_path:
        print(f"状态：{state_path}")


if __name__ == "__main__":
    main()
