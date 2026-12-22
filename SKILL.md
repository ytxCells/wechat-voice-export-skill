---
name: wechat-voice-export
description: 扫描 macOS 本地已落盘的微信 SILK 语音文件（.amr/.silk/.aud），批量转换为通用 MP3，并提供语音清单管理与转换报告。此技能应在用户要求"导出微信语音""语音转 MP3""批量转换微信语音""整理/管理语音文件"，或询问"怎么安装/怎么使用微信语音导出 Skill"等场景时使用。仅支持文件模式（已落盘的 SILK 文件），不处理微信 4.x 数据库内的语音。
agent_created: true
---

# 微信语音导出与转 MP3

## 概述

把 macOS 上已落盘的微信 SILK v3 语音文件批量转换为 MP3，全程本地处理、不联网、不上传。适用于微信 3.x 的 `FileStorage/Voice/` 目录，或用户手动导出的 `.amr`/`.silk` 文件集合。

**范围限制**：本技能仅处理文件模式（磁盘上的 SILK 文件）。微信 4.x 语音存于加密数据库 BLOB 中，本技能不处理；如用户需要，明确告知此限制。

## 安装与使用引导

当用户询问"怎么安装/怎么使用这个 Skill"时，按以下内容回答：

### 安装（安装后需重启 AI 客户端）

1. **GitHub（推荐）**：`git clone https://github.com/ytxCells/wechat-voice-export-skill.git ~/.workbuddy/skills/wechat-voice-export`
2. **导入 zip**：客户端 → 技能管理 → 导入 Skill → 选择 `wechat-voice-export.zip`
3. **手动放置**：把 `wechat-voice-export/` 目录复制到 `~/.workbuddy/skills/`

用户级路径 `~/.workbuddy/skills/`（全局可用），项目级 `<项目>/.workbuddy/skills/`（仅该项目）。
验证：重启后说"导出微信语音"，能进入扫描流程即成功。

### 使用

用户用自然语言说需求即可，本 Skill 自动触发并按下方工作流执行。典型说法：

- "把 `~/Downloads/微信语音` 里的语音转成 MP3"
- "导出微信语音，按原文件名保存"
- "帮我整理语音文件，转换成 MP3 放到桌面"

引导要点：
1. 让用户给出来源目录；不确定时按 `references/paths.md` 的常见路径尝试扫描。
2. 扫描后展示条数并请用户确认，再执行转换。
3. 转换后展示报告与输出目录。
4. 首次使用若扫描为 0，提示授予「完全磁盘访问权限」。

## 环境准备

首次使用前检查依赖，缺失则安装：

```bash
python3 -c "import pilk, lameenc" 2>/dev/null || python3 -m pip install pilk lameenc
```

- `pilk`：SILK v3 → PCM，原生支持微信 `\x02` 头
- `lameenc`：PCM → MP3，macOS 有预编译 wheel，无需 ffmpeg

## 工作流程

严格按以下顺序执行，每步都向用户反馈结果。

### 第 1 步：确认来源目录

用户给出目录路径，或未给出时，询问语音文件所在目录。可参考 `references/paths.md` 中的常见路径。若用户不确定路径，主动在这些常见目录尝试扫描。

### 第 2 步：扫描语音清单

```bash
python3 <skill>/scripts/scan_voices.py "<来源目录>" --output /tmp/wx_voices.json
```

脚本按文件头识别 SILK，输出条数与跳过数。向用户展示"发现 N 条语音"，让用户确认是否全部转换。

### 第 3 步：确认输出设置

向用户确认：
- 输出目录（默认 `~/Downloads/微信语音`）
- 命名规则：`date`（日期_序号，默认）、`orig`（保留原文件名），或自定义模板
- 比特率（默认 128）
- 并发数（默认 4，机器弱可用 1）

命名模板占位符：`{date}` `{time}` `{index}` `{orig}` `{hash8}`，例：
`--name-template "{date}_{orig}_{index}"`。

### 第 4 步：执行转换

```bash
python3 <skill>/scripts/convert.py --manifest /tmp/wx_voices.json --out "<输出目录>" --name date --report /tmp/wx_report.json
```

转换脚本自带：
- **幂等**：目标已存在则跳过
- **断点续转**：状态文件 `<输出目录>/.wxstate.json` 记录每条状态（done/failed/duplicate），重跑自动跳过已完成项
- **失败重试**：对上次失败的条目，加 `--retry-failed`
- **内容去重**：按源文件 MD5，相同内容只转第一份，其余标"重复"
- **失败兜底**：保留原始文件，仅清理临时 PCM
- **并发**：`--workers N` 控制线程数，实时打印百分比进度

禁用状态文件可加 `--no-state`；自定义状态路径用 `--state <路径>`。

### 第 5 步：生成并展示报告

```bash
python3 <skill>/scripts/report.py /tmp/wx_report.json
```

把 Markdown 报告展示给用户，重点说明成功数、失败数、跳过数、重复数、耗时、输出目录。有失败项时列出原因分类汇总，提示原始文件已保留。

## 关键约束

1. **隐私优先**：全程本地处理，不上传任何语音数据。
2. **不破坏源文件**：只读原始文件，转换失败也不删除；仅清理临时 PCM。
3. **幂等**：默认不覆盖已存在的目标文件，除非用户明确要求 `--overwrite`。
4. **失败不中断**：单条失败不影响批量，最终统一报告。
5. **权限提示**：若扫描为 0 且怀疑权限问题，提示用户为 AI 客户端授予「完全磁盘访问权限」。

## 资源

- `scripts/scan_voices.py`：扫描并识别 SILK 文件，输出 JSON 清单
- `scripts/convert.py`：批量转换，支持并发、断点续转、命名模板、内容去重、失败兜底
- `scripts/report.py`：渲染 Markdown 报告（含失败分类、耗时统计）
- `references/paths.md`：macOS 常见路径、权限、故障排查

## 常见用法示例

- "把 `~/Downloads/微信语音` 里的语音转成 MP3"
- "导出微信语音，按原文件名保存"
- "帮我整理语音文件，转换成 MP3 放到桌面"
