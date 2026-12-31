# CodingAgent

> **轻量、零外部强制依赖、同时提供「可视化 Web Studio（小白友好）」与「极客 CLI」双模式的 AI 研发提效 Agent 工具**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/core%20deps-0%20(stdlib%20only)-brightgreen.svg)](#环境要求与安装)
[![Web Studio + CLI](https://img.shields.io/badge/UI-Web%20Studio%20%2B%20CLI-blueviolet.svg)](#可视化界面效果图web-studio)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**CodingAgent** 是一个从 0 到 1 工程化实现的本地 AI 编程与研发效率 Agent。无论你是**刚入行的新手开发者**，还是偏好终端的**资深工程师**，都可以开箱即用：
- **🖥️ 可视化 Web Studio（推荐新手）**：一条命令 `codingagent ui` 自动打开浏览器工作台，内置一键快捷任务、流式对话、**图形化安全审批弹窗**、文件与 AST 骨架浏览、**红绿 Diff 与一键撤销（Undo）**，以及**页面内图形化模型配置**（无需手动编辑 `.env`，未配 Key 时自动进入离线体验模式）。
- **⌨️ 极客 CLI / REPL**：适合终端重度用户与 CI/CD 流水线自动化。

---

## 可视化界面效果图（Web Studio）

> 运行 `codingagent ui` 自动打开浏览器工作台，零命令行门槛、点点鼠标即可使用，同时提供极客 CLI 模式按需切换。

### 1. 主工作台：SSE 流式对话 + 可折叠工具卡片 + 交互式安全审批弹窗

<p align="center">
  <img src="docs/assets/web-studio-chat.svg" alt="CodingAgent Web Studio Main Workbench" width="100%" />
</p>

### 2. 零门槛模型与安全权限配置向导（网页内直接填 Key，无需手写 `.env`）

<p align="center">
  <img src="docs/assets/web-studio-settings.svg" alt="CodingAgent Web Studio Settings Wizard" width="100%" />
</p>

### 3. 新手一键项目导览、文件树源码预览 & 本地 0 Token AST 代码骨架

<p align="center">
  <img src="docs/assets/web-studio-explorer.svg" alt="CodingAgent Web Studio File Explorer and AST RepoMap" width="100%" />
</p>

### 4. 一键 Code Review、红绿 Diff 一键撤销（Undo）& MCP 外部工具面板

<p align="center">
  <img src="docs/assets/web-studio-diff-mcp.svg" alt="CodingAgent Web Studio Code Review, Diff Undo, and MCP Panel" width="100%" />
</p>

> 💡 **上传到 GitHub 后如需附加实拍演示视频（MP4）**：可直接用 macOS 自带录屏（`Cmd + Shift + 5`）录制浏览器操作 `codingagent ui` 的过程，将 `.mp4` 拖入任意 GitHub Issue 编辑框即可获得 GitHub 官方托管视频链接，粘贴到此处即可自动播放。

---

## 核心特性

- **双模交互（可视化 Web Studio + 极客 CLI）**：内置基于 Python 标准库 `ThreadingHTTPServer` 的本地 Web Studio（`codingagent ui`），无需安装 Node/npm/Gradio 即可获得现代化三栏可视化界面（流式对话、工具卡片、图形化审批弹窗、文件与 Diff 面板、网页内设置 API Key）；同时保留完整命令行体验。
- **零外部强制依赖（Zero-Dependency Core）**：核心引擎完全基于 Python 3.9+ 标准库实现（`urllib`、`http.server`、`sqlite3`、`ast`、`difflib`、`subprocess`），无需繁琐依赖冲突即可秒级启动；同时提供标准 `pyproject.toml` 打包支持。
- **多模型原生适配 + SSE 实时流式输出**：内置 OpenAI 兼容协议与 Anthropic 原生 Messages API 客户端（带自动指数退避重试与零依赖 SSE 增量解析，支持文本与 `tool_calls` 增量流式拼接），开箱支持 **OpenAI / DeepSeek / 通义千问 (Qwen) / Claude / OpenRouter / Ollama / vLLM**，并提供**离线 Mock 演示模式**。
- **MCP (Model Context Protocol) 生态工具接入**：内置零依赖 JSON-RPC 2.0 MCP 客户端，同时支持本地 **`stdio` 子进程**与远程 **`http/sse`** 两种传输方式；兼容标准 `mcpServers` JSON 配置（`.codingagent/mcp.json`），自动完成握手、工具发现并将外部工具无缝挂载到 `ToolRegistry` 与权限审批链路中。
- **AST 代码骨架感知（RepoMap）**：通过 Python AST 与多语言符号解析器（JS/TS/Go/Rust/Java）快速生成低 Token 消耗的项目骨架索引，让 Agent 秒懂大型仓库架构。
- **12 个高价值开发者内置工具**：覆盖目录树浏览、按行读取、正则全库检索、AST 骨架映射、精准局部编辑、全量写入、受控终端命令执行、Git（`status` / `diff` / `log`）以及跨会话长期项目记忆。
- **生产级安全护栏与 Human-in-the-Loop**：
  - `PathGuard` 严格封锁目录穿越（`../`），所有文件操作限定在当前 Workspace 内；
  - `CommandGuard` 静态拦截高危命令（如 `rm -rf /`、`mkfs`、Fork 炸弹）并高亮提示风险指令（如 `sudo`、`git push --force`）；
  - 支持 4 种审批模式：`safe`（写与执行需确认）、`auto`（自动审批常规操作，高危确认）、`yolo`（全自动，适合 CI/容器）、`readonly`（只读审计模式）。
- **事务式文件快照与 `/undo` 回滚**：Agent 每次创建或修改文件前都会记录快照并输出彩色 Unified Diff，随时可通过 `/diff` 审查或 `/undo` 一键回退。
- **工程化 Agent 底座**：
  - **上下文自动压缩（Context Compaction）**：按 Token 预算自动折叠早期对话，并严格保证 `assistant(tool_calls)` 与 `tool(result)` 原子成对不拆分，避免 API 报错；
  - **死循环防护（Loop Guard）**：自动检测连续重复工具调用并及时止损；
  - **可观测追踪（Observability Trace）**：每次调用的耗时、Token 消耗、工具入参与状态均以 JSONL 落盘至 `.codingagent/traces/`，便于排查与评测；
  - **项目级自定义规范**：支持 `.codingagent/rules.md` 注入团队代码规范与工作约定。

---

## 项目架构

### 整体系统架构图

```mermaid
flowchart TB
    User["开发者 (浏览器 Web Studio / CLI / Python SDK)"] --> WebUI["Web Studio (Browser SPA + SSE)<br/>src/codingagent/web/"]
    User --> CLI["CLI & Terminal UI Layer<br/>src/codingagent/cli/"]
    WebUI --> Workflows["研发工作流预设<br/>review / commit / explain / chat / run"]
    CLI --> Workflows
    Workflows --> Agent["Core ReAct Orchestrator<br/>CodingAgent (src/codingagent/core/agent.py)"]

    subgraph Core["Agent 编排核心 (src/codingagent/core/)"]
        Agent --> PromptBuilder["System Prompt Builder<br/>工作区上下文 + rules.md + 长期记忆"]
        Agent --> CtxMgr["Context Manager<br/>Token 估算 / 输出截断 / 原子压缩"]
        Agent --> LoopGuard["Loop Detector & Step Budget<br/>防死循环 / 最大步数控制"]
    end

    subgraph Providers["多模型适配层 (src/codingagent/providers/)"]
        Agent --> BaseLLM["BaseLLMProvider 抽象接口<br/>chat() & chat_stream() SSE"]
        BaseLLM --> OpenAI["OpenAICompatibleProvider<br/>OpenAI / DeepSeek / Qwen / Ollama / OpenRouter"]
        BaseLLM --> Anthropic["AnthropicProvider<br/>Claude Messages API + SSE"]
        BaseLLM --> Mock["MockProvider<br/>离线 Demo 与单元测试"]
    end

    subgraph SafetyAndTools["安全护栏与工具执行层 (src/codingagent/tools/ & mcp/)"]
        Agent --> Policy["ApprovalPolicy<br/>safe / auto / yolo / readonly"]
        Policy --> Registry["ToolRegistry (12 Built-in + @tool + MCP)"]
        Registry --> FS["Filesystem & Code Intel<br/>list_files / read_file / search_code / get_repo_map"]
        Registry --> Edit["Safe File Mutators<br/>write_file / edit_file + PathGuard"]
        Edit --> Undo["FileSnapshotJournal<br/>Unified Diff & /undo 回滚"]
        Registry --> Shell["RunCommandTool<br/>CommandGuard + Timeout"]
        Registry --> Git["Git Tools<br/>git_status / git_diff / git_log"]
        Registry --> MemTools["Memory Tools<br/>save_memory / search_memory"]
        Registry --> MCPBridge["MCPManager & MCPToolAdapter<br/>Stdio / HTTP-SSE JSON-RPC 2.0"]
    end

    subgraph Storage["持久化与可观测层"]
        SQLite[("SQLite StateStore<br/>.codingagent/state.db<br/>会话历史 & 长期记忆")]
        Trace[("JSONL TraceLogger<br/>.codingagent/traces/*.jsonl<br/>全链路延迟与 Token 审计")]
    end

    Agent --> SQLite
    MemTools --> SQLite
    Agent --> Trace
```

### ReAct 单轮执行流

```mermaid
sequenceDiagram
    participant Dev as 开发者
    participant Agent as CodingAgent Core
    participant Ctx as ContextManager
    participant LLM as LLM Provider
    participant Guard as Safety & Approval
    participant Tool as Local Tool

    Dev->>Agent: 输入研发任务 (Prompt)
    Agent->>Ctx: 检查 Token 预算，必要时原子压缩历史
    loop Step 1 .. max_steps
        Agent->>LLM: 发送 messages + tools JSON Schema
        LLM-->>Agent: 返回思考内容 / tool_calls / 最终回答
        alt 无 tool_calls
            Agent-->>Dev: 输出最终回答 + Token/步数统计
        else 包含 tool_calls
            Agent->>Guard: PathGuard / CommandGuard / ApprovalPolicy 校验
            alt 审批通过
                Guard->>Tool: 执行本地工具并截断超长输出
                Tool-->>Agent: 返回 ToolResult (写入 Trace)
            else 拒绝或拦截
                Guard-->>Agent: 返回安全拒绝原因给 LLM 调整策略
            end
        end
    end
```

### 目录结构

```text
CodingAgent/
├── .env.example                      # 环境变量模板（覆盖所有主流模型）
├── .github/workflows/ci.yml          # GitHub Actions 多版本 Python CI
├── pyproject.toml                    # PEP 621 标准项目打包与 `codingagent` 命令入口
├── README.md                         # 项目文档
├── CONTRIBUTING.md                   # 贡献指南
├── LICENSE                           # MIT 开源协议
├── docs/assets/
│   ├── web-studio-chat.svg           # 主工作台效果图（SSE 流式对话 + 工具卡片 + 安全审批）
│   ├── web-studio-settings.svg       # 图形化模型与安全权限配置向导效果图
│   ├── web-studio-explorer.svg       # 项目导览、文件树预览与 0 Token AST 代码骨架效果图
│   └── web-studio-diff-mcp.svg       # Code Review、彩色 Diff 一键撤销与 MCP 工具面板效果图
├── examples/
│   ├── custom_tool_example.py        # 通过 @tool 装饰器扩展自定义工具示例
│   ├── sample_mcp_server.py          # 零依赖本地 stdio MCP Server 示例
│   └── mcp.example.json              # `.codingagent/mcp.json` 配置模板
├── src/codingagent/
│   ├── __init__.py                   # 版本号与包导出
│   ├── __main__.py                   # `python -m codingagent` 入口
│   ├── types.py                      # 统一领域模型（Message/ToolCall/ToolResult/ApprovalMode 等）
│   ├── config.py                     # .env 解析、多模型预设、SSE 与 MCP 配置
│   ├── memory.py                     # SQLite 会话历史与长期项目记忆存储（StateStore）
│   ├── tracing.py                    # 结构化 JSONL 执行追踪器（TraceLogger）
│   ├── providers/
│   │   ├── base.py                   # BaseLLMProvider（同步 + chat_stream 流式接口）
│   │   ├── openai_compat.py          # OpenAI 兼容 HTTP & SSE 流式客户端
│   │   ├── anthropic.py              # Claude 原生 Messages API & SSE 流式客户端
│   │   └── mock.py                   # 离线演示与自动化测试用 MockProvider
│   ├── mcp/
│   │   ├── config.py                 # `.codingagent/mcp.json` 加载与 `${ENV}` 变量展开
│   │   ├── client.py                 # StdioMCPClient & HttpMCPClient（JSON-RPC 2.0 + SSE）
│   │   └── manager.py                # MCPManager 生命周期管理与 MCPToolAdapter 桥接
│   ├── tools/
│   │   ├── base.py                   # BaseTool、ToolRegistry 与 @tool 装饰器
│   │   ├── safety.py                 # PathGuard、CommandGuard 与 ApprovalPolicy
│   │   ├── undo.py                   # FileSnapshotJournal 事务快照与 Unified Diff 生成
│   │   ├── filesystem.py             # list_files / read_file / write_file / edit_file / search_code
│   │   ├── repo_map.py               # AST + 多语言代码骨架映射器（get_repo_map）
│   │   ├── shell.py                  # run_command 受控命令执行工具
│   │   ├── git_tools.py              # git_status / git_diff / git_log
│   │   └── memory_tools.py           # save_memory / search_memory
│   ├── core/
│   │   ├── context.py                # ContextManager（Token 估算与原子块历史压缩）
│   │   ├── prompts.py                # System Prompt 组装器（注入 rules.md 与长期记忆）
│   │   ├── agent.py                  # CodingAgent ReAct 编排主循环（支持 SSE 与 MCP）
│   │   └── workflows.py              # 研发提效工作流（Code Review / Commit / Architecture Explain）
│   ├── web/
│   │   ├── session_manager.py        # WebSessionManager（SSE 事件流与线程安全 ApprovalGate）
│   │   ├── server.py                 # 零依赖 ThreadingHTTPServer（REST + /api/chat/stream SSE）
│   │   └── static/                   # 纯原生零构建前端（index.html / styles.css / app.js）
│   └── cli/
│       ├── ui.py                     # 零依赖 ANSI 终端渲染器、实时流式打印与彩色 Diff
│       └── app.py                    # CLI 子命令（含 ui / mcp）与交互式 REPL 斜杠命令
└── tests/
    ├── test_config_and_memory.py     # 配置加载与 SQLite 持久化测试
    ├── test_tools_and_safety.py      # 工具、路径越界拦截、高危命令检测与 Undo 回滚测试
    ├── test_agent_loop.py            # ReAct 端到端闭环、死循环检测、上下文压缩与 CLI 测试
    ├── test_streaming.py             # OpenAI / Anthropic SSE 增量解析与流式回调测试
    ├── test_mcp.py                   # MCP 配置解析、Stdio 真实子进程闭环与 HTTP/SSE 客户端测试
    └── test_web_ui.py                # Web Studio 会话管理、浏览器审批、SSE 流与撤销回滚测试
```

---

## 环境要求与安装

### 环境要求

- **Python**: `>= 3.9`（已在 Python 3.9 / 3.10 / 3.11 / 3.12 验证）
- **Git**（可选，但建议安装以启用 `review` / `commit` / `git_*` 工具）
- **核心第三方依赖**: **无**（零强制依赖，克隆即可直接运行）

### 方式一：本地开发安装（推荐，注册全局 `codingagent` 命令）

```bash
git clone https://github.com/tanfangliangv-arch/codingagent.git
cd codingagent

# 可选：创建虚拟环境
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 可编辑模式安装（无需联网拉取额外依赖）
pip install --no-build-isolation -e .

# 验证安装
codingagent --version
```

### 方式二：零安装直接运行

无需 `pip install`，直接通过模块方式启动：

```bash
PYTHONPATH=src python3 -m codingagent demo
```

---

## 环境配置指南

复制 `.env.example` 为 `.env`，并根据你使用的模型提供商填入对应凭证：

```bash
cp .env.example .env
```

> **配置优先级**：CLI 参数（如 `--provider` / `--model`） > 系统环境变量 > 当前工作区 `.env` 文件 > Provider 内置默认值。

### 环境变量全表

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `CODINGAGENT_PROVIDER` | `openai` | 模型提供商：`openai` / `deepseek` / `qwen` / `anthropic` / `openrouter` / `ollama` / `mock` |
| `CODINGAGENT_MODEL` | 按 Provider 预设 | 具体模型名称，如 `gpt-4o`、`deepseek-chat`、`qwen-max`、`claude-sonnet-4-20250514` |
| `CODINGAGENT_API_KEY` | 自动回退对应厂商 Key | 通用 API Key（留空时会自动读取 `OPENAI_API_KEY` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` / `ANTHROPIC_API_KEY` / `OPENROUTER_API_KEY`） |
| `CODINGAGENT_BASE_URL` | 按 Provider 预设 | 自定义 API Base URL（支持企业中转代理、vLLM、OneAPI 等兼容端点） |
| `CODINGAGENT_APPROVAL_MODE` | `safe` | 权限审批模式：`safe` / `auto` / `yolo` / `readonly` |
| `CODINGAGENT_MAX_STEPS` | `20` | 单轮 ReAct 推理最大工具调用步数 |
| `CODINGAGENT_TEMPERATURE` | `0.2` | 采样温度（编程场景推荐 0.0 ~ 0.3） |
| `CODINGAGENT_MAX_CONTEXT_TOKENS` | `32000` | 上下文软预算上限，达到 85% 时触发自动压缩 |
| `CODINGAGENT_COMMAND_TIMEOUT` | `60` | `run_command` 终端命令超时时间（秒） |
| `CODINGAGENT_ENABLE_TRACE` | `true` | 是否在 `.codingagent/traces/` 写入结构化 JSONL 轨迹日志 |
| `CODINGAGENT_STREAM` | `true` | 是否开启 SSE 实时流式输出（CLI 也可通过 `--no-stream` 关闭） |
| `CODINGAGENT_MCP_CONFIG` | `.codingagent/mcp.json` | MCP Server 配置文件路径（CLI 也可通过 `--mcp-config` 指定） |

### 主流模型配置示例

<details>
<summary><b>1. DeepSeek（高性价比代码模型）</b></summary>

```env
CODINGAGENT_PROVIDER=deepseek
CODINGAGENT_MODEL=deepseek-chat
CODINGAGENT_API_KEY=<YOUR_DEEPSEEK_API_KEY>
```
</details>

<details>
<summary><b>2. OpenAI</b></summary>

```env
CODINGAGENT_PROVIDER=openai
CODINGAGENT_MODEL=gpt-4o
CODINGAGENT_API_KEY=<YOUR_OPENAI_API_KEY>
```
</details>

<details>
<summary><b>3. 通义千问 (Qwen / DashScope)</b></summary>

```env
CODINGAGENT_PROVIDER=qwen
CODINGAGENT_MODEL=qwen-max
CODINGAGENT_API_KEY=<YOUR_DASHSCOPE_API_KEY>
```
</details>

<details>
<summary><b>4. Anthropic Claude</b></summary>

```env
CODINGAGENT_PROVIDER=anthropic
CODINGAGENT_MODEL=claude-sonnet-4-20250514
CODINGAGENT_API_KEY=<YOUR_ANTHROPIC_API_KEY>
```
</details>

<details>
<summary><b>5. 本地 Ollama（完全隐私离线运行）</b></summary>

```env
CODINGAGENT_PROVIDER=ollama
CODINGAGENT_MODEL=qwen2.5-coder:14b
CODINGAGENT_BASE_URL=http://localhost:11434/v1
```
</details>

<details>
<summary><b>6. 无 API Key 体验模式（MockProvider）</b></summary>

```bash
codingagent demo
# 或
codingagent --provider mock chat
```
</details>

### 环境自检

配置完成后运行 `doctor` 命令一键检查 Python、Git、Workspace 与模型凭证状态：

```bash
codingagent doctor
```

---

## 快速上手与使用方式

### 0. 启动可视化 Web Studio（🌟 最推荐，新手 30 秒上手）

在任意项目目录下运行：

```bash
codingagent ui
# 或零安装直接启动：
PYTHONPATH=src python3 -m codingagent ui
# 可自定义端口或不自动打开浏览器：
codingagent ui --port 8765 --no-browser
```

打开浏览器 `http://127.0.0.1:8765` 后：
1. **未填 API Key 也能直接体验**：自动以离线演示模式启动，点击首页快捷卡片即可预览完整工具调用流；
2. **页面内一键配模型**：点击右上角 **「⚙️ 模型与权限设置」**，选择 DeepSeek / OpenAI / 通义千问 / Claude / Ollama 并填入你的 API Key 即可切换真实大模型（可选同步保存到本地 `.env`）；
3. **可视化安全兜底**：AI 修改代码或跑终端命令前会弹出审批确认框，右侧面板可随时查看红绿 Diff 并点击 **「↩️ 一键撤销 (Undo)」** 还原文件。

### 1. 交互式 AI 研发助手（终端 REPL）

在任意项目根目录运行：

```bash
codingagent chat
# 也可直接指定工作区、模型与模式
codingagent -w /path/to/repo -p deepseek --mode auto chat
```

在交互会话中支持以下**斜杠命令**：

| 命令 | 作用 |
| :--- | :--- |
| `/help` | 查看帮助 |
| `/map [path]` | 本地瞬时打印 AST 代码骨架（不消耗任何 Token） |
| `/diff` | 彩色查看本会话中 Agent 修改过的所有文件 Unified Diff |
| `/undo` | 一键回滚 Agent 最近一次文件修改或新建 |
| `/mode <safe\|auto\|yolo\|readonly>` | 动态切换审批安全级别 |
| `/stream [on\|off]` | 动态开启或关闭 SSE 流式输出 |
| `/mcp` | 查看已连接的 MCP Server 及自动挂载的外部工具 |
| `/compact` | 手动压缩早期对话历史，释放上下文窗口 |
| `/clear` | 清空当前对话历史（保留长期项目记忆） |
| `/status` | 查看当前会话 ID、模型、Token 统计、修改记录与 Trace 文件路径 |
| `/sessions` | 列出当前仓库所有已持久化的历史会话 |
| `/exit` | 退出交互模式 |

恢复历史会话继续开发：

```bash
codingagent sessions
codingagent --resume <session_id> chat
```

### 2. 单次任务直达（One-Shot）

```bash
codingagent run "帮我排查 tests/ 下单测失败的原因并修复代码"
codingagent --mode auto run "为 src/auth.py 补充边界条件单元测试并运行验证"
```

### 3. 内置研发提效工作流

```bash
# 自动化 Code Review（默认以 readonly 安全模式运行）
codingagent review                      # 审查当前工作区未提交改动
codingagent review --staged             # 审查 git add 暂存区改动
codingagent review --target main...HEAD # 审查当前分支相对 main 的全部提交

# 自动生成符合 Conventional Commits 规范的 Commit Message
codingagent commit

# 快速生成新项目架构导览与核心模块说明
codingagent explain

# 纯本地极速导出 AST 代码骨架（0 Token 消耗）
codingagent map src/

# 检查当前仓库配置的 MCP Servers 并列出发现的外部工具
codingagent mcp
codingagent --mcp-config examples/mcp.example.json mcp
```

---

## MCP Server 工具接入指南

CodingAgent 内置零依赖 **Model Context Protocol (MCP)** 客户端，兼容业界通用的 `mcpServers` JSON 配置格式。

### 1. 创建 `.codingagent/mcp.json`

支持本地 **`stdio`**（如 `npx`、`uvx`、`python3` 启动的 MCP Server）与远程 **`http`**（JSON-RPC POST / Streamable HTTP SSE）两种模式，并自动展开 `${ENV_VAR}` 环境变量：

```json
{
  "mcpServers": {
    "devtools": {
      "transport": "stdio",
      "command": "python3",
      "args": ["examples/sample_mcp_server.py"],
      "risk_level": "read",
      "timeout": 20
    },
    "github-mcp": {
      "transport": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {
        "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}"
      },
      "risk_level": "write"
    },
    "remote-docs": {
      "transport": "http",
      "url": "https://your-mcp-gateway.example.com/mcp",
      "headers": {
        "Authorization": "Bearer ${MCP_API_TOKEN}"
      },
      "risk_level": "read"
    }
  }
}
```

### 2. 工具命名与安全机制

- 外部工具会自动以 `mcp__<server_name>__<tool_name>` 命名注册进 `ToolRegistry`，避免与内置工具冲突；
- 所有 MCP 工具统一受 `ApprovalPolicy`（`safe` / `auto` / `yolo` / `readonly`）管控，可按 server 粒度配置 `risk_level`（`read` / `write` / `execute`）；
- 使用 `codingagent mcp` 或 REPL 内的 `/mcp` 命令随时查看连接状态与工具清单；会话退出时自动清理所有子进程。
- 仓库自带可运行的零依赖本地样例服务：[examples/sample_mcp_server.py](examples/sample_mcp_server.py) 和配置模板 [examples/mcp.example.json](examples/mcp.example.json)。

---

## 进阶定制与二次开发

### 1. 为仓库配置专属规范（`.codingagent/rules.md`）

在目标项目下创建 `.codingagent/rules.md`，CodingAgent 启动时会自动将其注入 System Prompt：

```markdown
- 所有新增 Python 函数必须附带完整 Type Hints 与 Google 风格 Docstring。
- 修改核心逻辑后必须运行 `pytest -q` 验证通过。
- 禁止修改 `migrations/` 目录下的历史迁移脚本。
```

### 2. 用 `@tool` 快速注册自定义工具（Python SDK）

CodingAgent 既是一个 CLI 工具，也可作为 Python SDK 嵌入你的自动化流水线。使用 `@tool` 装饰器 10 行代码即可扩展新工具（完整可运行示例见 [examples/custom_tool_example.py](examples/custom_tool_example.py)）：

```python
from codingagent.config import AgentConfig
from codingagent.core import CodingAgent
from codingagent.tools import tool
from codingagent.types import ToolRiskLevel

@tool(
    name="query_ci_status",
    description="Query latest CI build status for the current git branch.",
    parameters={
        "type": "object",
        "properties": {"branch": {"type": "string"}},
        "required": ["branch"],
    },
    risk_level=ToolRiskLevel.READ,
)
def query_ci_status(branch: str) -> str:
    return f"Branch `{branch}` latest CI status: PASSED"

config = AgentConfig.from_env(provider="deepseek", approval_mode="auto")
agent = CodingAgent(config=config)
agent.registry.register(query_ci_status)

result = agent.run("检查 main 分支的 CI 状态并总结。")
print(result.final_answer)
```

### 3. 接入自定义 LLM Provider

继承 `src/codingagent/providers/base.py` 中的 `BaseLLMProvider` 并实现 `chat(messages, tools, temperature) -> LLMResponse` 方法，然后在 `src/codingagent/providers/__init__.py` 注册即可。

### 4. 查看可观测追踪日志

每次对话的 LLM 请求耗时、Token 消耗与工具执行记录都会自动保存至 `.codingagent/traces/<session_id>.jsonl`，可直接用于性能分析、故障复现或接入评测集（Eval）。

---

## 运行测试

```bash
# 使用 Python 内置 unittest 运行全部测试（零额外依赖）
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 运行自定义工具扩展示例
PYTHONPATH=src python3 examples/custom_tool_example.py
```

---

## Roadmap

- [x] 支持本地可视化 **Web Studio**（三栏式浏览器工作台、图形化审批弹窗、网页内配置模型、文件/Diff/Undo 面板）
- [x] 支持 SSE 流式输出（OpenAI 兼容协议 & Anthropic Messages API 增量文本与 `tool_calls` 解析）
- [x] 支持 MCP（Model Context Protocol）客户端接入外部工具生态（Stdio & HTTP/SSE）
- [ ] 增强多文件并行 Patch 与 Git Worktree 隔离沙箱模式
- [ ] 内置轻量 SWE 评测脚本（基于 `.codingagent/traces/*.jsonl` 自动回放与统计成功率/Token 成本）

---

## 贡献与协议

欢迎提交 Issue 与 Pull Request！详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目基于 [MIT License](LICENSE) 开源。
