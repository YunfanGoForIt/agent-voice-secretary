# Agent Voice Secretary

一个运行在本地桌面端的 Agent 完成消息秘书台。

它会监听本机不同 AI Agent 的会话文件，在任务完成时弹出系统通知，提取最近几轮用户输入与助手结论，用大语言模型改写成简短、自然的秘书汇报，再通过 TTS 朗读出来。悬浮球单击即可打开桌面控制台。

## 主要功能

- **8 类 Agent 会话监听**：Kimi Code、DSH / DeepSeek Harness、StepCode、Antigravity、WorkBuddy、mcode / MiniMax Code、Codex、Claude Code。
- **只读取需要的正文**：不包含系统注入、模型思考、工具调用和工具结果；只接受本轮最后一次工具调用之后的最终答复，过程说明不会触发播报。
- **按来源识别完成事件**：支持 Codex `final_answer/task_complete`、Kimi `turn.ended`、DSH `turn/end`、Claude `end_turn` 等；Antigravity 使用 `DONE`、无工具调用和静默期判断。
- **子任务自动静音**：识别 DSH `parentSession` 与 `delegationDepth`，委派 Agent 的内部阅读和研究结果不作为独立用户任务播报。
- **上下文提取**：默认携带最近 6 轮“用户输入 + 该轮最后助手结论”，可调整为 1～10 轮。
- **秘书大语言模型**：支持任意 OpenAI 兼容 Chat Completions 接口，并可手动编辑秘书提示词。
- **多种 TTS**：小米 MiMo TTS（限时免费）、StepFun、MiniMax、OpenAI 标准 Speech API，以及 macOS / Windows 系统语音。
- **音乐自动暂停与恢复**：支持 Apple Music、Spotify 和网易云音乐，只恢复由秘书台实际暂停的应用。
- **本地控制台**：基于 React、Astryx 与 StyleX 的统一组件和主题，总览、播报记录、Token 与 TTS 用量、模型设置分别独立成页。
- **Electron 悬浮球**：纯图标、可拖动并记忆位置、可置顶，单击打开桌面控制台，方向键可微调位置；播放时显示声波动画，单击只停止本次播报并恢复音乐，不影响后续任务。
- **应用生命周期管理**：打开桌面应用时启动服务，退出应用时停止由应用启动的服务。
- **保存并重启一致性**：桌面端由 Electron 主进程统一重启后端并确认就绪，界面明确提示保存与重启结果、跨标签保留状态并实时显示当前运行配置；控制台令牌跨重启持久化，自动随应用打包自定义图标。
- **跨平台服务管理**：macOS LaunchAgent 与 Windows 当前用户 Run 项均提供命令行入口。

## 运行要求

当前已在 macOS Apple Silicon 上实际验证。其他环境需要相应系统依赖：

- Python 3.9 或更高版本；
- Node.js 20 或更高版本；
- macOS 或 Windows；
- `zstd`：读取 DSH / Codex 的压缩会话时需要；
- 本地安装 [`agent-session-reader`](https://github.com/YunfanGoForIt/agent-session-reader-skill)，默认位置为：

```text
~/.agents/skills/agent-session-reader/
```

可以通过 `SECRETARY_READER_PATH` 指定其他安装位置。

Electron 负责桌面端，不需要 Rust 或其他编译型桌面框架。

## 开发模式启动

```bash
git clone https://github.com/YunfanGoForIt/agent-voice-secretary.git
cd agent-voice-secretary
npm install
cp config.example.json config.json
cp .env.example .env
```

先编译 Astryx 控制台，再运行本地监听服务：

```bash
npm run build:web
python3 main.py start
```

再启动桌面应用：

```bash
npm run desktop
```

控制台默认地址：

```text
http://127.0.0.1:8765
```

也可以直接运行 `python3 main.py console` 打开该页面。

## 安装为 macOS 本地应用

当前打包目标是 **Apple Silicon（arm64）**：

```bash
npm run pack:mac
ditto "dist/mac-arm64/Agent Voice Secretary.app" "/Applications/Agent Voice Secretary.app"
open -a "Agent Voice Secretary"
```

打开应用后会自动启动悬浮球和监听服务；退出应用时，由应用启动的服务会同步停止。配置、密钥和运行数据位于：

```text
~/Library/Application Support/agent-voice-secretary/
```

打包过程使用 Electron Builder，不会修改原始 Agent 会话文件。

## 模型配置

进入桌面控制台的“模型设置”即可配置，不需要手动编辑 JSON。

### 秘书大语言模型

用于理解任务上下文并生成秘书汇报：

- OpenAI 兼容接口地址；
- 模型名称；
- API Key；
- 多行秘书提示词，可一键恢复默认。

每次任务完成只调用一次秘书模型。未配置 Key 或调用失败时，会明确标记为本地降级摘要。

### TTS 语音模型

用于朗读秘书汇报，可分别选择：

| 提供方 | 主要配置 |
| --- | --- |
| 系统语音 | 系统默认声音、离线回退 |
| 小米 MiMo | 接口地址、预置 / 克隆 / 设计模型、音色或克隆音频路径、语气指令、API Key |
| StepFun | Step Plan 地址、StepAudio 模型、音色 ID、表达指令、API Key |
| MiniMax | T2A 地址、Speech 模型、音色 ID、情绪、API Key |
| OpenAI | `/audio/speech` 地址、模型、音色、表达指令、API Key |

大语言模型与 TTS 可以使用不同供应商。StepFun 可以共用同一个 Key；使用 MiniMax 文字模型且未单独配置 `MINIMAX_API_KEY` 时，也会自动复用同域文字模型 Key。

小米 MiMo TTS 通过 `https://api.xiaomimimo.com/v1/chat/completions` 调用（不是标准 `/audio/speech`），三款 `mimo-v2.5-tts` / `voiceclone` / `voicedesign` 目前限时免费。未在 `.env` 或设置页配置 `MIMO_API_KEY` 时，会自动读取 macOS 钥匙串中 service 为 `mimo-api-key` 的条目；预置音色支持 `mimo_default`、`冰糖`、`茉莉`、`苏打`、`白桦`、`Mia`、`Chloe`、`Milo`、`Dean`，克隆模式直接在音色栏填本机 mp3/wav 路径即可。

长文本按供应商限制分段，全部合成并校验后才开始播放。WAV 播放超时按实际音频时长动态计算，不再与网络请求共用固定超时；服务停止时会终止播放进程并恢复音乐。

保存时只提交当前选中的 TTS 提供方，隐藏配置不会被误校验。API Key 留空表示保持不变，勾选“清除已保存 Key”才会主动删除。

## 音乐控制

语音真正开始播放前，秘书台才会暂停受支持的音乐；全部分段播放结束后恢复。不会提前在模型改写或云端合成阶段打断音乐。

默认受控应用：

```text
com.apple.Music
com.spotify.client
com.netease.163music
```

行为边界：

- 原本暂停的音乐不会被重新打开；
- 只恢复由秘书台暂停的应用；
- 播放失败和 TTS 降级时也会恢复；
- 控制助手退出、主服务停止或超时时，会自动恢复；
- 网易云音乐使用“控制”菜单中的“播放／暂停”状态，不盲发全局媒体键。

首次使用时，macOS 可能要求允许自动化或辅助功能权限。

## 命令行管理

```bash
python3 main.py doctor       # 检查依赖并逐源验证真实会话
python3 main.py start        # 后台启动
python3 main.py stop         # 停止服务
python3 main.py restart      # 重启服务
python3 main.py status       # 查看运行状态
python3 main.py console      # 打开控制台
python3 main.py install      # 安装登录自启动
python3 main.py uninstall    # 移除登录自启动
python3 main.py speak "测试"  # 测试当前 TTS
python3 main.py notify "测试" # 测试系统通知
python3 main.py summarize "一段完成消息" # 测试一次秘书改写
```

Windows 下可将 `python3` 换成 `py`。

> `install` 对应的是命令行后台服务的登录自启动，与桌面应用“打开启动、退出停止”的生命周期是两种运行方式。

## 常用配置项

通常直接通过桌面设置页修改即可，也支持 `.env` 和 `config.json`：

```dotenv
LLM_API_KEY=
LLM_API_BASE=https://api.stepfun.com/step_plan/v1
LLM_MODEL=step-3.7-flash
LLM_SYSTEM_PROMPT=

TTS_PROVIDER=system
TTS_FALLBACK_SYSTEM=true
TTS_PAUSE_OTHER_MEDIA=true
TTS_MACOS_MEDIA_APPS=com.apple.Music,com.spotify.client,com.netease.163music
```

其他常用项：

- `SECRETARY_CONTEXT_TURNS`：上下文轮数，默认 `6`；
- `SECRETARY_SETTLE_SECONDS`：完成稳定等待，默认 `4` 秒；
- `SECRETARY_RESCAN_INTERVAL`：新会话扫描间隔，默认 `10` 秒；
- `SECRETARY_RUNTIME_DIR`：运行数据目录；
- `SECRETARY_CONFIG`：非敏感配置文件路径；
- `SECRETARY_ENV_FILE`：密钥环境文件路径；
- `SECRETARY_READER_PATH`：Session Reader 安装路径。

## 性能设计

- 启动时只记录文件状态，不读取全部历史正文；
- 未变化的文件只检查大小和修改时间；
- 普通 JSONL 在第一次变化时补读必要历史，再增量读取；
- 压缩会话必须满足“文件变化 + 写入静默 + 最小读取间隔”才解压；
- 每个会话只保留有限数量的规范化消息；
- 新会话目录默认每 10 秒扫描一次。

## 隐私与安全

- 原始 Agent 会话始终只读，不修改、压缩或重建源文件。
- 控制台只监听 `127.0.0.1`，不暴露到局域网。
- 设置保存和服务重启需要每次启动随机生成的写操作令牌。
- 密钥只保存在本机 `.env`，设置接口不会返回完整密钥。
- `.env`、`config.json`、`.runtime/`、`node_modules/` 和 `dist/` 默认不进入 Git。
- 默认只提取用户与助手正文，不发送思考过程或工具输出。
- 只有你启用的秘书模型和 TTS 服务会收到清理后的文本；发送前会移除常见密钥、URL 和 Markdown 噪音。

## 项目结构

```text
agent-voice-secretary/
├─ main.py                  # Python 服务入口
├─ secretary/               # 监听、模型、TTS、设置、统计与服务管理
│  ├─ monitor.py            # 增量监听与完成判定
│  ├─ reader.py             # agent-session-reader 适配
│  ├─ llm.py                # 秘书提示词与改写
│  ├─ tts.py                # 三种云端 TTS 与系统语音
│  ├─ media.py              # 音乐暂停与恢复
│  ├─ settings.py           # 安全的设置持久化
│  ├─ store.py              # SQLite 事件与用量统计
│  └─ web.py                # 本地控制台 API
├─ desktop/                 # Electron 主进程、悬浮球与离线页
├─ web/                     # React + Astryx 控制台与 Vite 编译产物
├─ scripts/                 # 音乐控制与 Windows 启动脚本
├─ config.example.json
├─ .env.example
└─ package.json
```

## 验证状态

已在 macOS Apple Silicon 上完成：

- 8 类真实 Agent 会话诊断；
- 普通与压缩会话增量监听；
- 单次秘书模型调用与 Token 入库；
- 三种 TTS 的模拟协议与音频解码；
- 桌面悬浮球和独立控制台；
- 设置保存、提示词编辑与真实服务重启；
- Apple Music / Spotify / 网易云音乐控制；
- 本地应用打开启动、退出停止。

Windows 的通知、语音、播放、进程管理和自启动已实现并进行了平台模拟，**尚未完成真实 Windows 实机验收**。MiniMax Speech 2.8 已完成真实合成、WAV 解码、完整播放和 ASR 尾句回读验证；其他云端付费 LLM / TTS 是否可用以你的账户、模型和音色权限为准。

## 相关项目

- [`agent-session-reader-skill`](https://github.com/YunfanGoForIt/agent-session-reader-skill)：跨 Agent 会话发现与正文规范化。
- [`codex-tts`](https://github.com/YunfanGoForIt/codex-tts)：早期的 Codex 语音陪伴原型。
