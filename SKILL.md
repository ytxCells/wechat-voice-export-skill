---
name: wechat-voice-export
description: 导出微信语音为 MP3，支持两种模式：文件模式（macOS 已落盘的 SILK 文件 .amr/.silk/.aud，本地 pilk+lameenc 转码）和 chatlog 模式（微信 4.x 加密数据库，通过本地 chatlog HTTP API 导出）。此技能应在用户要求"导出微信语音""语音转 MP3""批量转换微信语音""整理/管理语音文件"，或询问"怎么安装/怎么使用微信语音导出 Skill"等场景时使用。
agent_created: true
---

# 微信语音导出与转 MP3

## 概述

导出微信语音为 MP3，全程本地处理、不联网、不上传。支持两种模式，按用户微信版本与数据形态选择：

| 模式 | 适用 | 原理 | 依赖 |
|---|---|---|---|
| **文件模式** | 微信 3.x 或手动导出的 SILK 文件 | 本地 pilk 解码 + lameenc 编码 | `pip install pilk lameenc` |
| **chatlog 模式** | 微信 4.x（加密数据库） | 调用本地 chatlog HTTP API，其 `/voice/<id>` 已实时转 MP3 | chatlog 服务已启动（仅标准库） |

### 模式选择（先判断再动手）

1. 用户给出语音目录 / `.amr` 文件 → **文件模式**
2. 用户是微信 4.x、语音在 `db_storage` 加密库 → **chatlog 模式**
3. 无法确定 → 先问用户，或按 `references/paths.md` 判断：存在 `FileStorage/Voice/` 用文件模式，只有 `db_storage/` 用 chatlog 模式

**chatlog 模式重要前提**：需要数据库密钥 + 已解密 + chatlog 服务运行中。密钥获取是独立难题（4.2.x 无确认可用方案），本技能不提供密钥工具。详见 `references/chatlog.md`，务必先读其中的合规说明。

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

严格按以下顺序执行，每步都向用户反馈结果。先用「模式选择」判断走哪条分支，再执行对应流程。

### 分支 A：文件模式（3.x / 已落盘 SILK）

#### 第 1 步：确认来源目录

用户给出目录路径，或未给出时，询问语音文件所在目录。可参考 `references/paths.md` 中的常见路径。若用户不确定路径，主动在这些常见目录尝试扫描。

#### 第 2 步：扫描语音清单

```bash
python3 <skill>/scripts/scan_voices.py "<来源目录>" --output /tmp/wx_voices.json
```

脚本按文件头识别 SILK，输出条数与跳过数。向用户展示"发现 N 条语音"，让用户确认是否全部转换。

#### 第 3 步：确认输出设置

向用户确认：
- 输出目录（默认 `~/Downloads/微信语音`）
- 命名规则：`date`（日期_序号，默认）、`orig`（保留原文件名），或自定义模板
- 比特率（默认 128）
- 并发数（默认 4，机器弱可用 1）

命名模板占位符：`{date}` `{time}` `{index}` `{orig}` `{hash8}`，例：
`--name-template "{date}_{orig}_{index}"`。

#### 第 4 步：执行转换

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

#### 第 5 步：生成并展示报告

```bash
python3 <skill>/scripts/report.py /tmp/wx_report.json
```

把 Markdown 报告展示给用户，重点说明成功数、失败数、跳过数、重复数、耗时、输出目录。有失败项时列出原因分类汇总，提示原始文件已保留。

### 分支 B：chatlog 模式（微信 4.x）

**先读 `references/chatlog.md` 的合规说明与密钥现状**，并向用户说明：原版 chatlog 已因合规原因删除，密钥获取在 4.2.x 无确认可用方案，本模式仅在其服务已运行时可用。

#### 第 1 步：探测服务

```bash
python3 <skill>/scripts/chatlog_export.py --check
```

三个接口（联系人/群聊/会话）都不通时，提示用户先启动 chatlog 服务并确认地址（`--base-url`，默认 `http://127.0.0.1:5030`）。

#### 第 2 步：确定 talker

```bash
python3 <skill>/scripts/chatlog_export.py --list-talks
```

让用户从会话/联系人列表中选择，或用户直接给出 talker（wxid / 群 ID / 昵称）。

#### 第 3 步：（可选）确认语音字段

若导出时报"未识别到语音"或"未找到 voice id"，先 inspect：

```bash
python3 <skill>/scripts/chatlog_export.py --inspect --talker <talker> --limit 5
```

查看真实 JSON 的 `type`/`subType` 与 voice id 字段名，必要时调整脚本的 `VOICE_ID_KEYS`。

#### 第 4 步：导出语音

```bash
python3 <skill>/scripts/chatlog_export.py --talker <talker> --time "<时间范围>" \
    --out "<输出目录>" --name-template "{date}_{orig}_{index}" --report /tmp/wx_report.json
```

- `--time` 可选，如 `2026-01-01` 或 `2026-01-01~2026-12-31`
- 支持 `--workers N` 并发、`--overwrite` 覆盖、`--max-messages` 限制拉取量
- 按 voice id 去重，chatlog 已完成 SILK→MP3 转码，无需 pilk/lameenc

#### 第 5 步：展示报告

```bash
python3 <skill>/scripts/report.py /tmp/wx_report.json
```

## 关键约束

1. **隐私优先**：全程本地处理，不上传任何语音数据。
2. **不破坏源文件**：只读原始文件，转换失败也不删除；仅清理临时 PCM。
3. **幂等**：默认不覆盖已存在的目标文件，除非用户明确要求 `--overwrite`。
4. **失败不中断**：单条失败不影响批量，最终统一报告。
5. **权限提示**：若扫描为 0 且怀疑权限问题，提示用户为 AI 客户端授予「完全磁盘访问权限」。
6. **chatlog 合规**：使用 chatlog 模式前必须提示合规风险（原项目已删除、密钥获取无保障、仅限本人数据）；本技能不提供解密/密钥工具，只调用本地 API。

## 资源

- `scripts/scan_voices.py`：扫描并识别 SILK 文件，输出 JSON 清单（文件模式）
- `scripts/convert.py`：批量转换，支持并发、断点续转、命名模板、内容去重、失败兜底（文件模式）
- `scripts/chatlog_export.py`：通过 chatlog HTTP API 导出 4.x 语音（chatlog 模式，仅标准库）
- `scripts/report.py`：渲染 Markdown 报告（含失败分类、耗时统计）
- `references/paths.md`：macOS 常见路径、权限、故障排查
- `references/chatlog.md`：chatlog 模式合规说明、密钥现状、用法与两种模式对比

## 常见用法示例

- "把 `~/Downloads/微信语音` 里的语音转成 MP3"
- "导出微信语音，按原文件名保存"
- "帮我整理语音文件，转换成 MP3 放到桌面"
- "我微信是 4.x，导出张三的语音"（→ 走 chatlog 模式，先探测服务）
