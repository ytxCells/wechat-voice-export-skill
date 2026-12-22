#!/usr/bin/env python3
"""通过 chatlog 本地 HTTP API 导出微信 4.x 语音为 MP3（纯标准库，无需 pilk/lameenc）。

前提：chatlog 服务已启动且数据库已解密（默认 http://127.0.0.1:5030）。
chatlog 的 /voice/<id> 接口会实时把 SILK 解码并编码为 MP3，本脚本只负责下载落盘。

用法:
    # 1. 探测服务
    python3 chatlog_export.py --check

    # 2. 列出会话，确定 talker
    python3 chatlog_export.py --list-talks

    # 3. 查看某会话消息原始结构（确认语音字段名，排查用）
    python3 chatlog_export.py --inspect --talker wxid_xxx --limit 5

    # 4. 导出语音
    python3 chatlog_export.py --talker wxid_xxx --out ~/Downloads/微信语音 --report /tmp/r.json

依赖: 仅 Python 标准库（urllib/json/concurrent.futures）。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

DEFAULT_BASE = "http://127.0.0.1:5030"
ILLEGAL_CHARS = re.compile(r'[/\\:*?"<>|]')
TPL_FIELDS = re.compile(r"\{(date|time|index|orig|hash8)\}")

# 语音消息识别：微信 type 34 = 语音；chatlog 可能用 subType/content 标记
VOICE_TYPES = {34, 34.0, "34"}
VOICE_CONTENT_MARKERS = ("<voicemsg", "[语音]", "voicemsg")
# 从消息中提取 voice id 的候选字段（按优先级）
VOICE_ID_KEYS = (
    "voice_id", "voiceId", "voice", "voice_id", "media_id", "mediaId",
    "msg_id", "msgId", "newMsgId", "svrId", "newmsg_id", "id", "pk",
)


class ChatlogError(Exception):
    """chatlog 服务或数据异常。"""


def api_get(base, path, params=None, timeout=15):
    """GET chatlog API，返回解析后的 JSON。"""
    url = base.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise ChatlogError(f"HTTP {exc.code} {path}") from exc
    except urllib.error.URLError as exc:
        raise ChatlogError(f"无法连接 chatlog 服务 {base}：{exc.reason}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        # 语音等非 JSON 响应原样返回
        return raw


def parse_rows(data):
    """把 API 返回值归一化为记录列表。兼容 data/list/rows 等包装。"""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("data", "list", "rows", "items", "records"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def is_voice(msg):
    """判断一条消息是否为语音。"""
    if not isinstance(msg, dict):
        return False
    for key in ("type", "msgType", "msg_type"):
        if msg.get(key) in VOICE_TYPES:
            return True
    for key in ("subType", "sub_type", "subtype"):
        if msg.get(key) in VOICE_TYPES:
            return True
    content = str(msg.get("content", ""))
    if any(marker in content.lower() for marker in VOICE_CONTENT_MARKERS):
        return True
    # 内容里直接带 voice 字段也视为语音
    if any(k in msg for k in ("voice_id", "voiceId", "voice")):
        return True
    return False


def extract_voice_id(msg):
    """从消息中提取 voice id，兼容多种字段名与嵌套 contents。"""
    if not isinstance(msg, dict):
        return None
    candidates = [msg]
    nested = msg.get("contents") or msg.get("media") or msg.get("extra")
    if isinstance(nested, dict):
        candidates.append(nested)

    for scope in candidates:
        for key in VOICE_ID_KEYS:
            value = scope.get(key)
            if value is None:
                continue
            if isinstance(value, (str, int)) and str(value).strip():
                return str(value)
            if isinstance(value, dict):
                for inner in ("id", "voice_id", "voiceId", "media_id"):
                    if value.get(inner) is not None:
                        return str(value[inner])
    # 最后尝试从 content 里的 <voicemsg ...> 属性提取
    content = str(msg.get("content", ""))
    match = re.search(r'voicemsgid="?(\d+)"?', content, re.I)
    if match:
        return match.group(1)
    return None


def msg_time(msg):
    """从消息中提取时间字符串，返回 datetime 或 None。"""
    for key in ("time", "timestamp", "createTime", "create_time", "msgtime"):
        value = msg.get(key)
        if value is None:
            continue
        try:
            if isinstance(value, (int, float)):
                if value > 1e12:
                    value /= 1000
                return datetime.fromtimestamp(value)
            return datetime.fromisoformat(str(value))
        except (ValueError, TypeError, OSError):
            continue
    return None


def build_name(msg, index, rule, template, src_hash):
    """生成输出文件名，与 convert.py 命名规则保持一致。"""
    dt = msg_time(msg)
    date_part = dt.strftime("%Y%m%d") if dt else "unknown"
    time_part = dt.strftime("%H%M%S") if dt else "000000"
    date_full = dt.strftime("%Y%m%d_%H%M%S") if dt else "unknown"

    if template:
        values = {
            "date": date_part, "time": time_part,
            "index": f"{index:03d}",
            "orig": f"voice_{index:03d}",
            "hash8": src_hash[:8],
        }
        stem = TPL_FIELDS.sub(lambda m: values[m.group(1)], template)
    elif rule == "orig":
        stem = f"voice_{index:03d}"
    else:
        stem = f"{date_full}_{index:03d}"

    stem = ILLEGAL_CHARS.sub("_", stem).strip().strip(".")
    return f"{stem or f'voice_{index:03d}'}.mp3"


def download_voice(base, voice_id, dst, timeout=30):
    """下载 /voice/<id>，返回 (状态, 结果字典)。"""
    started = time.monotonic()
    url = f"{base.rstrip('/')}/voice/{urllib.parse.quote(str(voice_id), safe='')}"
    req = urllib.request.Request(url, headers={"Accept": "audio/mpeg"})
    tmp = dst + ".tmp"
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
        size = os.path.getsize(tmp)
        if size == 0:
            raise ChatlogError("响应为空")
        os.replace(tmp, dst)
        with open(dst, "rb") as fh:
            md5 = hashlib.md5(fh.read()).hexdigest()
        return "ok", {
            "source": f"voice/{voice_id}", "target": dst,
            "name": os.path.basename(dst), "size": size, "md5": md5,
            "duration_ms": 0, "elapsed_s": round(time.monotonic() - started, 3),
        }
    except Exception as exc:  # noqa: BLE001
        if os.path.exists(tmp):
            os.remove(tmp)
        err_type = "io" if isinstance(exc, OSError) else "other"
        return "failed", {
            "source": f"voice/{voice_id}", "target": dst,
            "reason": f"{type(exc).__name__}: {exc}", "error_type": err_type,
            "elapsed_s": round(time.monotonic() - started, 3),
        }


def do_check(base):
    """探测服务与各接口可用性。"""
    print(f"chatlog 服务地址：{base}")
    endpoints = [
        ("/api/v1/contact", "联系人"),
        ("/api/v1/chatroom", "群聊"),
        ("/api/v1/session", "会话"),
    ]
    ok = 0
    for path, label in endpoints:
        try:
            data = api_get(base, path)
            rows = parse_rows(data)
            print(f"  [OK] {label} {path} — {len(rows)} 条")
            ok += 1
        except ChatlogError as exc:
            print(f"  [失败] {label} — {exc}")
    if ok == 0:
        print("\n服务不可用。请确认：chatlog 已启动、数据库已解密、地址正确（--base-url）。")
        sys.exit(1)
    print(f"\n{ok}/{len(endpoints)} 个接口可用，服务正常。")


def do_list_talks(base):
    """列出会话，供用户确定 talker。"""
    for path, label in (("/api/v1/session", "会话"), ("/api/v1/contact", "联系人")):
        try:
            rows = parse_rows(api_get(base, path))
        except ChatlogError as exc:
            print(f"{label}获取失败：{exc}", file=sys.stderr)
            continue
        print(f"\n=== {label}（{len(rows)} 条）===")
        for row in rows[:100]:
            if not isinstance(row, dict):
                continue
            name = (row.get("name") or row.get("nickname") or row.get("remark")
                    or row.get("talker") or row.get("userName") or row.get("wxid") or "")
            talker = (row.get("talker") or row.get("wxid") or row.get("userName")
                      or row.get("user_name") or "")
            print(f"  {talker}\t{name}")
        if len(rows) > 100:
            print(f"  ... 另有 {len(rows) - 100} 条未显示")


def do_inspect(base, args):
    """打印原始消息 JSON，便于确认语音字段名。"""
    params = {"format": "json"}
    if args.talker:
        params["talker"] = args.talker
    if args.time:
        params["time"] = args.time
    params["limit"] = args.limit
    data = api_get(base, "/api/v1/chatlog", params)
    rows = parse_rows(data)
    print(f"共 {len(rows)} 条消息，以下为前 {min(len(rows), args.limit)} 条原始结构：\n")
    for i, row in enumerate(rows[:args.limit], 1):
        print(f"--- [{i}] is_voice={is_voice(row)} voice_id={extract_voice_id(row)} ---")
        print(json.dumps(row, ensure_ascii=False, indent=2)[:1500])


def do_export(base, args):
    """主流程：拉取语音消息并并发下载 MP3。"""
    os.makedirs(args.out, exist_ok=True)
    params = {"format": "json"}
    if args.talker:
        params["talker"] = args.talker
    if args.time:
        params["time"] = args.time
    params["limit"] = args.limit

    all_rows = []
    offset = 0
    while True:
        page_params = dict(params, offset=offset)
        try:
            data = api_get(base, "/api/v1/chatlog", page_params)
        except ChatlogError as exc:
            print(f"拉取聊天记录失败：{exc}", file=sys.stderr)
            sys.exit(1)
        rows = parse_rows(data)
        if not rows:
            break
        all_rows.extend(rows)
        offset += len(rows)
        if len(rows) < args.limit or offset >= args.max_messages:
            break
    all_rows = all_rows[: args.max_messages]

    voice_msgs = [(i, m) for i, m in enumerate(all_rows, 1) if is_voice(m)]
    print(f"拉取 {len(all_rows)} 条消息，识别语音 {len(voice_msgs)} 条")
    if not voice_msgs:
        print("未识别到语音消息。建议先运行 --inspect 查看原始字段，"
              "确认 type/subType 或 voice id 字段名。", file=sys.stderr)
        sys.exit(1)

    results = {"ok": [], "failed": [], "skipped": [], "duplicate": []}
    pending = []
    seen = {}
    for index, msg in voice_msgs:
        voice_id = extract_voice_id(msg)
        if not voice_id:
            results["failed"].append({
                "source": f"msg#{index}", "target": "",
                "reason": "未找到 voice id（用 --inspect 查看字段）", "error_type": "other",
            })
            continue
        # 用 voice_id 作去重键
        if voice_id in seen:
            results["duplicate"].append({
                "source": f"voice/{voice_id}", "duplicate_of": seen[voice_id], "md5": voice_id,
            })
            continue
        seen[voice_id] = f"voice/{voice_id}"
        # 占位 hash 用于命名（下载后无法预知内容 hash）
        placeholder_hash = hashlib.md5(voice_id.encode()).hexdigest()
        name = build_name(msg, index, args.name, args.name_template, placeholder_hash)
        dst = os.path.join(args.out, name)
        if os.path.exists(dst) and not args.overwrite:
            results["skipped"].append({
                "source": f"voice/{voice_id}", "target": dst, "reason": "目标已存在",
            })
            continue
        pending.append((voice_id, dst))

    started = time.monotonic()
    total = len(pending)
    if total:
        print(f"待下载 {total} 条，并发 {args.workers} 线程")
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {
                executor.submit(download_voice, base, vid, dst, args.timeout): (vid, dst)
                for vid, dst in pending
            }
            for done_count, future in enumerate(as_completed(futures), 1):
                status, item = future.result()
                results[status].append(item)
                pct = done_count * 100 // total
                print(f"[{done_count}/{total} {pct}%] {status}: {item['source']}")

    elapsed = round(time.monotonic() - started, 2)
    summary = {
        "total": len(voice_msgs), "ok": len(results["ok"]),
        "failed": len(results["failed"]), "skipped": len(results["skipped"]),
        "duplicate": len(results["duplicate"]),
        "out_dir": os.path.abspath(args.out), "elapsed_s": elapsed,
        "name_rule": args.name_template or args.name, "workers": args.workers,
        "mode": "chatlog", "results": results,
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(f"\n完成：成功 {summary['ok']}，失败 {summary['failed']}，"
          f"跳过 {summary['skipped']}，重复 {summary['duplicate']}，耗时 {elapsed}s")
    if args.report:
        print(f"报告：{args.report}（可用 report.py 渲染）")


def main():
    parser = argparse.ArgumentParser(description="通过 chatlog API 导出微信 4.x 语音为 MP3")
    parser.add_argument("--base-url", default=DEFAULT_BASE, help=f"chatlog 服务地址，默认 {DEFAULT_BASE}")
    parser.add_argument("--check", action="store_true", help="探测服务可用性")
    parser.add_argument("--list-talks", action="store_true", help="列出会话/联系人")
    parser.add_argument("--inspect", action="store_true", help="打印消息原始 JSON（排查字段）")
    parser.add_argument("--talker", help="聊天对象（wxid、群 ID、昵称等）")
    parser.add_argument("--time", help="时间范围，如 2026-01-01 或 2026-01-01~2026-12-31")
    parser.add_argument("--limit", type=int, default=100, help="每页条数，默认 100")
    parser.add_argument("--max-messages", type=int, default=1000, help="最多拉取消息数，默认 1000")
    parser.add_argument("--out", help="输出目录")
    parser.add_argument("--name", choices=["date", "orig"], default="date")
    parser.add_argument("--name-template", help="自定义命名模板")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--timeout", type=int, default=30, help="单条下载超时秒数")
    parser.add_argument("--report", help="报告 JSON 路径")
    args = parser.parse_args()

    base = args.base_url
    if args.check:
        do_check(base)
        return
    if args.list_talks:
        do_list_talks(base)
        return
    if args.inspect:
        do_inspect(base, args)
        return
    if not args.out:
        print("错误：导出模式需要 --out 指定输出目录", file=sys.stderr)
        sys.exit(1)
    do_export(base, args)


if __name__ == "__main__":
    main()
