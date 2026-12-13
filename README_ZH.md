<div align="center">

# 🎭 AgentDuet

**轻量级、终端原生的多 Agent 对话与协作框架（Multi-Agent Conversation Harness）**

*在同一个命令行中统一调度 Google Antigravity (Gemini)、OpenAI Codex 及更多 Coding Agent —— 支持共享上下文、独立原生会话、真并行响应与多轮结构化辩论。*

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-22C55E.svg)](LICENSE)
[![Tests](https://github.com/zhongqi-nku/AgentDuet/actions/workflows/tests.yml/badge.svg)](https://github.com/zhongqi-nku/AgentDuet/actions/workflows/tests.yml)
[![Version](https://img.shields.io/badge/version-0.2.0-6366F1.svg)](pyproject.toml)

[English](README.md) | **简体中文** · [架构设计](docs/architecture.md) · [开发指南](docs/development.md) · [使用示例](examples/multi_agent_debate.md)

</div>

---

## ✨ 为什么做 AgentDuet？

现在的 Coding Agent 各有所长（例如 Gemini 擅长全局架构与理论推导，Codex 擅长严谨审查与边界条件），但同时使用多个 Agent 时，往往需要在不同终端窗口之间来回切换、手动复制粘贴上下文。

与 [Stably AI Orca](https://github.com/stablyai/orca) 这类完整的 IDE + Git Worktree 编排平台不同，**AgentDuet** 聚焦于一个更轻、更专注的问题：

> **一个终端，连接多个已有 Coding Agent，无需额外配置 API Key，直接共享上下文并展开高质量交叉讨论。**

| 维度 | 分别开多个 CLI 终端 | 完整 Agent 平台（如 Orca） | **AgentDuet** |
| :--- | :--- | :--- | :--- |
| **产品形态** | 割裂的终端标签页 | 完整 IDE + Worktree + GUI | **轻量级、终端原生对话框架** |
| **账号认证** | 各自登录 | 平台 + CLI 配置 | **直接复用本机 `agy` / `codex` 登录态** |
| **跨模型上下文** | 手动复制粘贴 | 依赖 Worktree / 消息系统 | **三层上下文架构（共享记录 + 增量同步零重复）** |
| **协作方式** | 一次只问一个模型 | 任务 DAG 编排 | **随手指定 `gemini,` / `codex,` / `both,` + `/debate` 辩论** |
| **运行依赖** | 无 | 桌面端运行时 | **核心纯 Python 标准库（可选 `rich` 美化）** |

---

## 🖥️ 终端交互预览

```text
╭──────────────────── AgentDuet · Session 20261213-1128 ────────────────────╮
│ Workspace: ~/projects/video-research                                      │
│ Agents:    GEMINI, CODEX                                                  │
│ Routing:   gemini, <msg>  |  codex, <msg>  |  both, <msg>                 │
│ Commands:  /debate [rounds] <topic>  |  /sessions  |  /export  |  /help   │
╰───────────────────────────────────────────────────────────────────────────╯

you> gemini, 请从有限时间增益角度分析误差传播问题。
╭────────────────── GEMINI (Antigravity CLI) (2.14s) ───────────────────────╮
│ 可以从局部扰动的有限时间增益出发，建立单步误差放大与长时退化之间的上界...  │
╰───────────────────────────────────────────────────────────────────────────╯

you> codex, 请批判性审查 Gemini 刚才的观点。
╭────────────────────── CODEX (Codex CLI) (1.87s) ──────────────────────────╮
│ 需要区分局部线性增益与非线性长期演化，否则理论结论可能无法解释实际视频崩坏...│
╰───────────────────────────────────────────────────────────────────────────╯

you> gemini，你回应一下 Codex 的质疑，并给出可验证的实验方案。
you> /debate 3 如何稳定自回归视频生成？
```

---

## 🚀 核心特性（v0.2.0）

- **🎯 灵活路由**：支持 `gemini,`、`codex,`、`both,`、`@gemini`、别名 `agy,` 以及中文标点 `gemini，...`，随时切换单模型深挖或双模型并行。
- **🧠 三层上下文管理**：维护全局共享对话记录（Shared Context），同时为每个 Agent 保留独立的原生 CLI 会话（`--conversation` / `codex exec resume`）与游标 `last_seen_turn_id`，只增量注入对方的新发言，**避免重复塞入历史上下文**。
- **⚡ 真并行与故障隔离**：`both,` 与 `/debate` 使用 `asyncio.gather` 并发调用；某个 CLI 超时或认证失效时，另一个模型的结果依然正常返回并保存。
- **🤖 目标驱动的自主双 AI 对话（`/auto`）**：你只给目标，Gemini 与 Codex 通过每轮顺手更新的 **共享黑板（Shared Blackboard：`Agreed` / `Open Issues` / `Current Draft`）** 一来一回接力讨论，达成共识自动停机并触发防死循环熔断；支持 **`unattended` 全程无人值守** 和 **`interactive` 遇分歧暂停询问人类** 两种模式。
- **🗣️ 多轮结构化辩论（Debate Engine）**：`/debate 3 <议题>` 自动完成 **Round 1 独立提案 → Round 2 交叉质疑（显式引用对方论点）→ Round 3 回应收敛 → Coordinator 综合报告**。
- **💾 会话持久化与分支**：支持 `/sessions`、`/resume` 恢复、`/fork` 对话分支、`/compact` 滚动压缩以及 `/export` 导出 Markdown 报告。
- **🧪 零账号体验与自动化测试**：使用 `agentduet --demo` 可离线体验全部交互；内置 Mock CLI 测试套件，无需付费账号即可通过 `pytest`。

---

## 🏗️ 系统架构

```mermaid
flowchart TB
    User["终端输入<br/>gemini, / codex, / both, / /debate"] --> Router["ConversationRouter<br/>意图与目标路由"]
    Router --> Session["SessionManager & DebateEngine<br/>并行调度 · 故障隔离 · 多轮辩论"]
    Session <--> Context["三层 ContextManager<br/>共享上下文 + 各 Agent 独立记忆游标"]
    Session <--> Store["SessionStore<br/>原子 JSON 持久化 & Markdown 导出"]
    Session --> A1["AntigravityAdapter<br/>agy -p --output-format json"]
    Session --> A2["CodexAdapter<br/>codex exec --json"]
    Session -.-> A3["v0.2 扩展适配器<br/>agy acp · codex app-server · Claude Code"]
```

完整架构与 v0.2 协议演进路线见 [docs/architecture.md](docs/architecture.md)。

---

## 📦 快速开始

### 1. 安装

```bash
git clone https://github.com/zhongqi-nku/AgentDuet.git
cd AgentDuet
pip install -e ".[tui,dev]"
```

### 2. 检查本机 Agent CLI 状态

```bash
agentduet doctor
```

### 3. 启动使用

```bash
# 进入交互式多 Agent 终端
agentduet

# 离线体验模式（无需外部 CLI 认证）
agentduet --demo

# 恢复历史会话
agentduet --session <session_id>
```

---

## ⌨️ 常用命令速查

### 交互式命令

| 输入 | 作用 |
| :--- | :--- |
| `gemini, <消息>` / `gemini，<消息>` | 指定发送给 Gemini（自动携带共享上下文） |
| `codex, <消息>` / `@codex <消息>` | 指定发送给 Codex（自动携带共享上下文） |
| `both, <消息>` / `@both <消息>` | **并行**发给两个 Agent |
| `/auto [-u\|-i] [轮数] <目标>` | 启动自主双 AI 接力对话直至收敛（`-u` 无人值守 / `-i` 遇关键分歧问你） |
| `/debate [轮数] <议题>` | 启动多轮结构化交叉辩论（默认 3 轮） |
| `/agents` | 查看各 CLI 状态、原生会话 ID 与同步游标 |
| `/history` | 查看共享对话历史 |
| `/compact` | 将较早对话压缩为滚动摘要 |
| `/sessions` / `/resume <id>` | 列出或恢复已保存会话 |
| `/fork [标题]` | 从当前进度分叉出一个独立新会话 |
| `/export <文件名.md>` | 导出完整对话记录为 Markdown |
| `/clear` / `/help` / `/quit` | 清空上下文 / 帮助 / 保存并退出 |

### 单次命令行调用

```bash
agentduet ask gemini "分析这个模块的并发模型"
agentduet ask codex "检查会话持久化层的边界条件"
agentduet ask both "对比两种流式音频缓存方案的优缺点"
agentduet debate --rounds 3 "如何稳定自回归视频生成？"
agentduet auto --mode unattended --max-turns 6 --output ./design.md "设计一套低延迟流式缓存方案"
agentduet auto --mode interactive --max-turns 6 "权衡量化精度与首帧延迟"
agentduet sessions
```

---

## 🧪 运行测试

```bash
pytest -q
```

所有测试均基于本地 Mock CLI 子进程与确定性模拟器，无需联网或付费账号即可在本地与 GitHub Actions 中稳定运行。

---

## 🗺️ 路线图

- [x] 统一 `AgentAdapter` 接口（`AntigravityAdapter`、`CodexAdapter`、`MockAdapter`）
- [x] 单模型与双模型并行路由（`gemini,`、`codex,`、`both,`）
- [x] 三层共享上下文、增量注入与滚动压缩
- [x] 会话保存、恢复、分叉与 Markdown 导出
- [x] 多轮结构化 Debate Engine（`/debate`）
- [x] 目标驱动的自主双 AI 对话 + 共享黑板 + 无人值守/人工介入双模式（`/auto`）
- [x] Mock CLI 自动化测试与 GitHub Actions CI
- [ ] 升级至 `agy acp`（ACP）与 `codex app-server` 持久流式协议 *(v0.3)*
- [ ] 基于 Textual 的全屏流式终端 TUI *(v0.3)*
- [ ] 扩展更多适配器（Claude Code、Gemini CLI、Orca Bridge）

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。欢迎提交 Issue 或 PR 贡献你常用的 Coding Agent 适配器！
