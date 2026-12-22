# wechat-voice-export（微信语音导出与转 MP3）

一个 [WorkBuddy](https://www.workbuddy.cn/) AI Skill：把微信语音批量导出为通用 MP3。支持两种模式——**文件模式**（微信 3.x 已落盘的 SILK 文件）和 **chatlog 模式**（微信 4.x 加密数据库，通过本地 chatlog API 导出）。

**全程本地处理，不联网、不上传，隐私数据不出本机。**

## 两种模式

| 模式 | 适用 | 原理 | 依赖 |
|---|---|---|---|
| **文件模式** | 微信 3.x、手动导出的 SILK 文件 | 本地 pilk 解码 + lameenc 编码 | `pip install pilk lameenc` |
| **chatlog 模式** | 微信 4.x（加密数据库） | 调用本地 chatlog HTTP API，其 `/voice/<id>` 已实时转 MP3 | chatlog 服务已启动（仅标准库） |

**如何选**：有 `FileStorage/Voice/` 目录或 `.amr` 文件 → 文件模式；只有 `db_storage/` 加密库 → chatlog 模式。

## 功能

**文件模式**：
- 按**文件头**识别 SILK 语音，不依赖扩展名
- **并发批量**转换（`--workers N`，默认 4），实时百分比进度
- **断点续转**：状态文件记录每条状态，重跑自动跳过已完成项；失败项可 `--retry-failed` 重试
- **内容去重**：按源文件 MD5，相同内容只转第一份
- 幂等（目标已存在则跳过）、失败兜底（保留原始文件）

**chatlog 模式**：
- 通过 chatlog API 拉取聊天记录、筛选语音、并发下载 MP3
- 支持 `--inspect` 查看真实消息结构，适配不同字段
- 按 talker / 时间范围过滤，带语音元数据

**通用**：
- **命名模板**：`{date}` `{time}` `{index}` `{orig}` `{hash8}` 自由组合
- 生成 Markdown 转换报告（成功 / 失败分类 / 跳过 / 重复 / 耗时 / 大小）

## 范围限制与合规

- **文件模式**：仅处理磁盘上已落盘的 SILK 文件，无法读取微信 4.x 数据库。
- **chatlog 模式**：需要数据库密钥 + 已解密 + chatlog 服务运行中。**密钥获取是独立难题**，微信 4.2.x 目前无确认可用方案，本 Skill 不提供密钥工具。
- **合规提醒**：原版 `sjzar/chatlog` 已于 2025-10 因微信官方函件删除全部代码，现存 forks 无官方维护。chatlog 模式仅可处理你自己合法拥有的数据，风险自负。详见 [`references/chatlog.md`](references/chatlog.md)。

## 依赖

文件模式需安装（chatlog 模式无需，仅标准库）：

```bash
python3 -m pip install pilk lameenc
```

- `pilk`：SILK v3 → PCM，原生支持微信 `\x02` 头
- `lameenc`：PCM → MP3，macOS 有预编译 wheel，无需 ffmpeg

已在 Python 3.13 + macOS arm64 验证通过。

## 安装

安装后需**重启 WorkBuddy 客户端**才能生效。三种方式任选其一：

### 方式一：从 GitHub 安装（推荐）

```bash
git clone https://github.com/ytxCells/wechat-voice-export-skill.git \
    ~/.workbuddy/skills/wechat-voice-export
```

### 方式二：导入 zip 包

1. 下载 `wechat-voice-export.zip`（仓库 Releases 或本地打包）
2. WorkBuddy 客户端 → 技能管理 → 导入 Skill → 选择该 zip
3. 重启客户端

### 方式三：手动放置

把 `wechat-voice-export/` 整个目录复制到 `~/.workbuddy/skills/`，重启客户端。

> 用户级 Skills 路径：`~/.workbuddy/skills/`（所有项目可用）
> 项目级 Skills 路径：`<项目>/.workbuddy/skills/`（仅该项目可用）

### 验证安装

重启后对 AI 说一句 **"导出微信语音"**，能进入语音扫描流程即表示安装成功。

## 使用

### 方式一：自然语言（推荐）

直接对 AI 客户端说需求，Skill 会自动触发并引导：

| 你说 | AI 会做 |
|---|---|
| "把 `~/Downloads/微信语音` 里的语音转成 MP3" | 文件模式：扫描 → 列清单 → 你确认 → 转换 → 出报告 |
| "导出微信语音，按原文件名保存" | 文件模式：保留原文件名 |
| "帮我整理语音文件，转成 MP3 放桌面" | 文件模式：输出到桌面 |
| "我微信是 4.x，导出张三的语音" | chatlog 模式：探测服务 → 选会话 → 导出 MP3 |

**典型 3 步**：

1. **给来源**：告诉 AI 语音目录路径；不确定就直接说"微信语音目录"，AI 会按 `references/paths.md` 的常见路径尝试扫描
2. **确认清单**：AI 展示"发现 N 条语音"，你确认是否全部转换及输出设置
3. **取结果**：AI 转换后给出报告（成功 / 失败 / 重复 / 耗时）和输出目录

**首次使用提醒**：

- macOS 访问 `~/Library/Containers/...` 需给 AI 客户端授予「完全磁盘访问权限」（系统设置 → 隐私与安全性 → 完全磁盘访问）
- AI 会自动检查 `pilk` / `lameenc` 依赖，缺失时按提示安装即可

Skill 内部按 5 步工作流执行：确认来源 → 扫描清单 → 确认设置 → 批量转换 → 生成报告。详见 [`SKILL.md`](SKILL.md)。

## 目录结构

```
wechat-voice-export/
├── SKILL.md                  # 触发词 + 双模式工作流 + 约束
├── scripts/
│   ├── scan_voices.py        # 文件模式：扫描 SILK 文件，输出 JSON 清单
│   ├── convert.py            # 文件模式：批量转码（pilk + lameenc）
│   ├── chatlog_export.py     # chatlog 模式：通过本地 API 导出 4.x 语音
│   └── report.py             # 渲染 Markdown 报告
└── references/
    ├── paths.md              # macOS 常见路径、权限、故障排查
    └── chatlog.md            # chatlog 模式合规说明、密钥现状、用法
```

## 命令行直用（进阶，可跳过 AI 客户端）

### 文件模式

```bash
# 1. 扫描
python3 scripts/scan_voices.py "<来源目录>" --output /tmp/wx_voices.json

# 2. 转换（并发 4 线程 + 断点续转）
python3 scripts/convert.py --manifest /tmp/wx_voices.json --out "~/Downloads/微信语音" \
    --name date --workers 4 --report /tmp/wx_report.json

# 3. 报告
python3 scripts/report.py /tmp/wx_report.json
```

常用变体：

```bash
# 自定义命名：日期_原名_序号
python3 scripts/convert.py --manifest /tmp/wx_voices.json --out "$OUT" \
    --name-template "{date}_{orig}_{index}"

# 重试上次失败的条目
python3 scripts/convert.py --manifest /tmp/wx_voices.json --out "$OUT" --retry-failed

# 串行、禁用状态文件
python3 scripts/convert.py --manifest /tmp/wx_voices.json --out "$OUT" --workers 1 --no-state
```

状态文件默认在输出目录 `.wxstate.json`，记录每条源文件（按 MD5）的 done/failed/duplicate 状态。

### chatlog 模式（微信 4.x，需服务已启动）

```bash
# 1. 探测服务
python3 scripts/chatlog_export.py --check

# 2. 列出会话，确定 talker
python3 scripts/chatlog_export.py --list-talks

# 3. 导出（可按时间过滤）
python3 scripts/chatlog_export.py --talker wxid_xxx --time "2026-01-01~2026-12-31" \
    --out "~/Downloads/微信语音" --report /tmp/wx_report.json

# 4. 报告
python3 scripts/report.py /tmp/wx_report.json
```

若识别不到语音，用 `--inspect --talker xxx --limit 5` 查看消息原始 JSON 确认字段。详见 [`references/chatlog.md`](references/chatlog.md)。

## 隐私与合规

- 全部处理在本地完成，只读源文件、不删除、不上传；临时 PCM 文件转换后自动清理。
- 访问 `~/Library/Containers/...` 可能需要给 AI 客户端授予「完全磁盘访问权限」。
- chatlog 模式仅处理你自己合法拥有的数据；原版 chatlog 已因合规原因删除，现存 forks 无官方维护，使用前请了解风险。

## License

MIT
