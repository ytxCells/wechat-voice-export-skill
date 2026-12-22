# chatlog 模式参考（微信 4.x）

## 重要前置说明

### 合规现状（务必先读）

- **原版 `sjzar/chatlog` 已于 2025-10 删除全部代码**，作者收到微信官方函件，明确说明核心功能存在合规风险。
- 目前流传的是 forks（如 chatlog Alpha、chatlog-bot 等），**无官方维护、无安全更新**。
- 本 Skill 的 chatlog 模式**只调用本地 HTTP API 下载 MP3**，不参与数据库解密、不提供密钥工具，也不内置任何 chatlog 二进制。
- 仅可用于**导出你自己合法拥有的聊天数据**，遵守微信用户协议与当地法规。风险自负。

### 密钥获取：最大的技术障碍

微信 4.x 语音在加密数据库 BLOB 中，chatlog 需先拿到数据库密钥才能解密并提供 API。密钥获取现状：

| 路径 | 原理 | 现状 |
|---|---|---|
| 原版 chatlog `key` | 内存扫描 | macOS 4.0.3.80 以上失效（官方 FAQ） |
| chatlog Alpha | Frida Hook `CCKeyDerivationPBKDF` | arm64 已验证；4.2.x 有「捕获 0 次派生」的实测报告；需关闭 SIP |
| Wechat-MCP | LLDB + 临时签名副本 | 支持 4.2.1，但仅限特定 build（270601/270604） |

**结论**：密钥获取是独立难题，本 Skill 不解决它。若你已通过其他方式拿到密钥、解密数据库并启动 chatlog 服务，本模式即可工作。

## 前置条件

1. chatlog 已安装、数据库已解密、HTTP 服务已启动（默认 `http://127.0.0.1:5030`）
2. 仅 Python 标准库，无需 pilk/lameenc（chatlog 的 `/voice/<id>` 已实时转 MP3）

## 使用流程

```bash
# 1. 探测服务（确认 3 个接口可用）
python3 scripts/chatlog_export.py --check

# 2. 列出会话，确定 talker
python3 scripts/chatlog_export.py --list-talks

# 3.（可选）查看某会话消息原始结构，确认语音字段名
python3 scripts/chatlog_export.py --inspect --talker wxid_xxx --limit 5

# 4. 导出语音
python3 scripts/chatlog_export.py --talker wxid_xxx \
    --out ~/Downloads/微信语音 --name-template "{date}_{orig}_{index}" \
    --report /tmp/wx_report.json

# 5. 渲染报告
python3 scripts/report.py /tmp/wx_report.json
```

## 关键设计

- **语音识别**：按 `type=34`（微信语音）或 content 含 `<voicemsg` / `[语音]` 标记，兼容多种字段名
- **voice id 提取**：按候选字段 `voice_id` / `voiceId` / `media_id` / `msgId` / `id` 等依次尝试，也支持从 content 的 `voicemsgid` 属性提取
- **字段不匹配怎么办**：先跑 `--inspect` 看真实 JSON；若字段特殊，需调整脚本中的 `VOICE_ID_KEYS` / `is_voice()`
- **去重**：按 voice id 去重（下载后无法预知内容 hash，故用 id 作为键）
- **服务不可达**：`--check` 会明确提示；默认地址不符时用 `--base-url`

## 两种模式对比

| 维度 | 文件模式 | chatlog 模式 |
|---|---|---|
| 微信版本 | 3.x 落盘 SILK | 4.x 加密数据库 |
| 前置依赖 | pip 装 pilk/lameenc | chatlog 服务已启动 |
| 密钥 | 不需要 | 需要（独立难题） |
| 转码 | 本地脚本 | chatlog API 完成 |
| 联系人/时间元数据 | 无（靠文件名/mtime） | 有（来自聊天记录） |
| Python 依赖 | pilk + lameenc | 仅标准库 |
| 合规风险 | 低（只读自己的文件） | 高（依赖第三方工具、涉及 DB 解密） |
