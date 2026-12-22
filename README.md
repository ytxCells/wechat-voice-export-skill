# wechat-voice-export（微信语音导出与转 MP3）

一个 [WorkBuddy](https://www.workbuddy.cn/) AI Skill：把 macOS 上已落盘的微信 SILK v3 语音文件（`.amr` / `.silk` / `.aud`）批量转换成通用 MP3。

**全程本地处理，不联网、不上传，隐私数据不出本机。**

## 功能

- 按**文件头**识别 SILK 语音，不依赖扩展名
- 批量转换，自带幂等（目标已存在则跳过）、去重（源文件 MD5）、失败兜底（保留原始文件）
- 支持两种命名：`日期_序号`（默认）或保留原文件名
- 生成 Markdown 转换报告（成功 / 失败 / 跳过 + 时长 + 大小）

## 范围限制

仅支持**文件模式**（磁盘上已落盘的 SILK 文件）。微信 4.x 语音存于加密数据库 BLOB 中，本 Skill **不处理**数据库模式。

## 依赖

```bash
python3 -m pip install pilk lameenc
```

- `pilk`：SILK v3 → PCM，原生支持微信 `\x02` 头
- `lameenc`：PCM → MP3，macOS 有预编译 wheel，无需 ffmpeg

已在 Python 3.13 + macOS arm64 验证通过。

## 安装

方式一：在 WorkBuddy 中导入 `wechat-voice-export.zip`。

方式二：把本仓库目录放到 `~/.workbuddy/skills/` 后重启客户端。

## 用法

对 AI 客户端说人话即可，例如：

- "把 `~/Downloads/微信语音` 里的语音转成 MP3"
- "导出微信语音，按原文件名保存"
- "帮我整理语音文件，转换成 MP3 放到桌面"

Skill 会按 5 步工作流执行：确认来源 → 扫描清单 → 确认设置 → 批量转换 → 生成报告。详见 [`SKILL.md`](SKILL.md)。

## 目录结构

```
wechat-voice-export/
├── SKILL.md                  # 触发词 + 5 步工作流 + 约束
├── scripts/
│   ├── scan_voices.py        # 扫描并识别 SILK 文件，输出 JSON 清单
│   ├── convert.py            # 批量转码（pilk + lameenc）
│   └── report.py             # 渲染 Markdown 报告
└── references/
    └── paths.md              # macOS 常见路径、权限、故障排查
```

## 命令行直用

```bash
# 1. 扫描
python3 scripts/scan_voices.py "<来源目录>" --output /tmp/wx_voices.json

# 2. 转换
python3 scripts/convert.py --manifest /tmp/wx_voices.json --out "~/Downloads/微信语音" --name date --report /tmp/wx_report.json

# 3. 报告
python3 scripts/report.py /tmp/wx_report.json
```

## 隐私

全部处理在本地完成，只读源文件、不删除、不上传；临时 PCM 文件转换后自动清理。访问 `~/Library/Containers/...` 可能需要给 AI 客户端授予「完全磁盘访问权限」。

## License

MIT
