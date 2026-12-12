# Context Card

[![Release](https://img.shields.io/github/v/release/Shawn1565/antigravity-context-card?style=flat-square&color=7c3aed)](https://github.com/Shawn1565/antigravity-context-card/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10+%20(Zero%20pip)-3b82f6?style=flat-square)](https://www.python.org/)
[![Google Antigravity](https://img.shields.io/badge/Google%20Antigravity-Desktop%20%7C%20IDE%20%7C%20CLI-f97316?style=flat-square)](https://antigravity.google)

[English](#english) · [中文简介](#中文简介)

> **See *what* is eating your 512K context—and reply in one click in your own voice.**
> Built 100% on Antigravity's official MCP App, Hooks, and CLI `statusLine` APIs. Pure Python 3.10+ stdlib—zero `pip install`, zero `app.asar` patching.

<p align="center">
  <img src="./assets/full-window-preview.png" alt="Context Card side panel in Google Antigravity" width="880" />
</p>

<a id="english"></a>

## Why install Context Card?

Antigravity's built-in context popup shows 3 totals (`Instructions & tools`, `Conversation`, `Free`). **Context Card** keeps those exact 3 totals—and opens the hood on what actually matters during long agent sessions:

1. **Pinpoint token bloat in 1 second**
   - Splits **Instructions & tools** into `System tools`, `Memory files`, `Skills catalog`, and `System prompt`, and splits **Conversation** into `Messages`, `Thinking`, `Tool calls & outputs`, `Loaded skills`, and `Checkpoints`—click group headers to collapse back to the 3-line summary anytime.
   - Live **Prompt Cache %** telemetry, clickable `Memory files` / `Loaded skills` / `Outputs` drawers, and automatic per-window session binding.
2. **One-click Personalized Suggested Replies (`Send →` & `tmux` `Alt+y`)**
   - When Antigravity finishes a turn, Context Card drafts **1 primary reply + 2 distinct alternatives** tailored to *your* phrasing—silently learning from your accepts, edits, and manual replies in local SQLite.
   - Works across Desktop, IDE, and terminal (`Alt+y` fills the `agy` prompt without pressing Enter). Supports your existing Google subscription (`agy`), your own Gemini API key, or local Ollama / OpenAI-compatible endpoints.
3. **Zero client hacking, zero `pip` dependencies**
   - Ships a pure Python stdlib MCP stdio server + pre-built single-file UI (`dist/app.html`). Never patches `app.asar` or breaks client updates.

<p align="center">
  <img src="./assets/cli-preview.png" alt="Context Card CLI statusLine and tmux Alt+y fill" width="760" />
</p>

---

## Privacy & Prerequisites

- **Local context tracking**: All context parsing, caching, and habit SQLite storage stay strictly local. Installing via Marketplace, `agy plugin install`, or `git clone` makes **zero network calls** until you configure Suggested Replies in the `⚙` drawer (or pass an API key via env vars).
- **Suggested Replies data flow**: When enabled (or when you use the convenience one-line installer without `--no-agy` / `-NoAgy` while signed into `agy`), Context Card sends recent dialogue snippets and distilled local style samples from past replies to your chosen provider (Google `agy` subscription, Gemini API, or local Ollama / OpenAI-compatible server). Disable anytime in `⚙` Settings or via `cli_setup.py auth clear`.
- **Requires Python 3.10+** (no `pip install` or Node.js required; runs locally on Desktop, IDE, and CLI—not Remote Agents).
  - **Windows Marketplace / Git install note**: If `python3` is not mapped to a real Python 3.10+ binary on your Windows `PATH`, run once after installing:
    ```powershell
    python "$env:USERPROFILE\.gemini\config\plugins\context-card\configure_windows.py"
    ```

---

## Quick Install

**Antigravity CLI (macOS / Linux):**
```bash
agy plugin install https://github.com/Shawn1565/antigravity-context-card
```

**One-Line Installer (optionally binds signed-in `agy` subscription; pass `--no-agy` / `-NoAgy` to stay offline):**
```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.sh | bash

# macOS / Linux + CLI statusLine & tmux Alt+y
curl -fsSL https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.sh | bash -s -- --cli

# macOS / Linux (strictly offline, skip agy CLI auto-setup)
curl -fsSL https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.sh | bash -s -- --no-agy
```
```powershell
# Windows PowerShell (zero-Git, skips WindowsApps stubs, configures Python automatically)
irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1 | iex
```

Start a new chat or click **`+ → Context`** in Antigravity's right side panel.

---

<details>
<summary><strong>Advanced Setup: CLI statusLine, tmux shortcuts, BYOK / Ollama & Local Dev</strong></summary>

### Antigravity CLI (`agy`) & `tmux` Integration
```bash
python3 ~/.gemini/config/plugins/context-card/cli_setup.py install
```
- Stacks a compact color context bar below `agy`'s built-in status line (use `--replace` to replace it; `uninstall` restores your prior config).
- Binds `Alt+y` (or `Prefix + y`) to fill the top suggestion into `agy` panes and `Alt+u` to cycle alternatives—zero delay in non-`agy` panes.

### Suggested Replies Auth Options
Configure once inside the panel's `⚙` Settings drawer (shared automatically across Desktop, IDE, and CLI), or via CLI:
```bash
python3 ~/.gemini/config/plugins/context-card/cli_setup.py auth agy     # Reuse Google subscription (zero API key)
python3 ~/.gemini/config/plugins/context-card/cli_setup.py auth gemini  # BYOK Gemini API key (~1s latency)
python3 ~/.gemini/config/plugins/context-card/cli_setup.py auth clear   # Clear saved auth config (note: shell GEMINI_API_KEY env still applies if set)
```
Local Ollama or OpenAI-compatible endpoints can also be configured in the `⚙` drawer (`OpenAI-compatible` provider + Base URL + Model).

### Local Development & Tests
```bash
# Run unit & zero-dependency MCP stdio tests
python3 -m unittest discover -s tests -v

# Rebuild the single-file MCP App UI (dist/app.html)
cd ui && npm install && npm run build
```

</details>

---

<a id="中文简介"></a>

## 中文简介

**一眼看清 512K 上下文到底被什么吃掉了，还能用你的口吻一键回复。**

Antigravity 内置弹窗只显示 3 个总数（`Instructions & tools`、`Conversation`、`Free`），**Context Card** 在完全对齐这 3 大分组的前提下，帮你进一步拆出细节并提速日常对话：

- **细粒度上下文透视**：把固定底座拆成工具定义 / 规则文件 / 技能目录 / 系统提示，把对话拆成文字 / 思考 / 工具输出 / 已读技能，支持一键折叠回 3 行总览，附带实时 **Prompt Cache 命中率** 与规则/技能/产物文件一键跳转。
- **个性化一键建议回复（`Send →` & `tmux` `Alt+y`）**：Antigravity 每轮回复结束自动起草 1 条主建议 + 2 条备选，并在本地 SQLite 默默学习你的表达习惯；支持复用 Google 订阅（`agy`）、自带 Gemini Key 或本地 Ollama。
- **零侵入 & 零 `pip` 依赖**：100% 基于官方 MCP App + Hooks + CLI `statusLine` 协议，纯 Python 3.10+ 标准库运行，不修改客户端文件。
- **隐私透明**：上下文统计与习惯库 **100% 本地存储**；通过商店 / `agy plugin install` 安装默认零外呼（一键安装脚本如检测到已登录 `agy` 会顺带启用订阅建议，可加 `--no-agy` / `-NoAgy` 保持纯离线）。启用建议回复后，会把近期对话片段及本地提炼的历史回复风格样本发往你指定的模型（可在 `⚙` 设置或 `cli_setup.py auth clear` 随时关闭）。

**安装方式**：
- **macOS / Linux**：`agy plugin install https://github.com/Shawn1565/antigravity-context-card`（或一键脚本 `curl -fsSL https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.sh | bash`）
- **Windows**：推荐 `irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1 | iex`；若从插件商店直接安装且未配置 `python3`，安装后执行一次 `python "$env:USERPROFILE\.gemini\config\plugins\context-card\configure_windows.py"` 即可。

## License

MIT
