# macOS 微信语音路径与故障排查

## 语音文件特征

微信语音是 SILK v3 编码，与扩展名无关，按文件头识别：

| 格式 | 文件头 | 说明 |
|---|---|---|
| 微信语音 | `\x02#!SILK_V3` | 主流，首字节多一个 `0x02` |
| 标准 SILK | `#!SILK_V3` | 标准格式 |

常见扩展名：`.amr`、`.silk`、`.aud`、`.aud.silk`，也可能无扩展名。
`scan_voices.py` 按文件头识别，不依赖扩展名。

## 常见语音目录（macOS）

按微信版本不同，语音可能在以下位置。优先用 `scan_voices.py` 扫描，避免手动找路径：

| 版本 | 典型路径 |
|---|---|
| 微信 3.x（沙盒） | `~/Library/Containers/com.tencent.xinWeChat/Data/Library/Application Support/微信/<wxid>/FileStorage/Voice/` |
| 微信 3.x（非沙盒） | `~/Library/Application Support/微信/<wxid>/FileStorage/Voice/` |
| 微信 4.x | `~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/<账号>/db_storage/`（语音在加密 DB 中，文件模式不适用） |

> 文件模式只处理已落盘的 SILK 文件。微信 4.x 语音存在数据库 BLOB 中，需数据库模式（未纳入本版本）。

## 权限问题

- macOS 访问 `~/Library/Containers/...` 可能需要给 AI 客户端授予「完全磁盘访问权限」。
- 若扫描结果为 0，先确认目录存在且有读取权限：`ls -la <目录>`。

## 常见失败原因

| 现象 | 原因 | 处理 |
|---|---|---|
| `No module named pilk` | 依赖未装 | `python3 -m pip install pilk lameenc` |
| `ModuleNotFoundError: lameenc` | 同上 | 同上 |
| 单条失败 reason 含解码错误 | 非 SILK 或被二次加密 | 保留原始文件，跳过即可 |
| 目标已存在被跳过 | 幂等设计 | 需要覆盖时加 `--overwrite` |
| 转换后无声 | 采样率不匹配 | 尝试 `--sample-rate 16000` |

## 采样率说明

微信语音 SILK 常见 24000 Hz，少数老语音为 16000 Hz。默认 24000；若某批转换后无声或变速，改用 16000 重试。

## 隐私

全部处理在本地完成，不联网、不上传。临时 PCM 文件在转换后自动删除。
