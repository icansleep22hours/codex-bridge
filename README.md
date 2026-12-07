# Codex Bridge

中文文档 · [English](README.en.md)

**用 Chat 模式解决 Codex 模式不说人话的关键痛点** 

**让 Chat 负责沟通，让 Codex 负责改代码。** 在一个 ChatGPT 对话里查看 Codex 做了什么、讨论下一步，并在确认后把指令发回原来的 Codex 会话。

## 为什么做这个插件

做一个复杂项目时，我喜欢先跟 Chat 讨论。它比较容易把我的想法讲清楚，也擅长把一堆背景、实验结果和限制整理成几个可以决策的问题，甚至个人感觉它的思路比其他模式更加灵活。但真正要改代码、跑测试或核对复现结果时，我更愿意把执行交给 Codex。

麻烦出在两边怎么接上。Codex 的内容读起来真的很费劲，而且它的进展报告往往从实现细节讲起，读完还得自己提炼「到底做了什么、为什么、下一步该做什么」。以前我会把这段报告复制到 Chat，请它用更容易读懂的方式解释，再把讨论后的指令复制回 Codex。每轮都要搬运上下文，还得防着漏掉限制条件或贴错会话，太累了。因此，我做了这个插件。

**Codex Bridge 省掉的是这段搬运。** Chat 通过桥接读取指定的 Codex 会话，结合你在 Chat 里说过的目标来解释进展、拟定下一步。你核对过方案后，可以让 Chat 把指令发回同一个 Codex 会话。用起来有点像让 Gemini 帮你梳理思路，再指挥 GPT 做事。这里用 ChatGPT 的 Chat 和 Codex 完成配合，省了一份额外的 Gemini 订阅。

如果你也被 Codex 的「非人语言体系」折磨过，希望这个插件能让你少费点劲。觉得好用的话，记得给我点个 **Star**！

## 可以做什么

| 功能 | 在 Chat 里怎么用 |
| --- | --- |
| 找到原会话 | 按标题或 `codex://threads/…` 链接找会话。开启 `all-projects` 后，可以跨项目搜索本机的活跃和归档会话，新项目有会话记录后也能搜到。 |
| 查看进展 | 读历史、查看状态和最新结果，继续查看上一次检查后的更新。 |
| 给出下一步建议 | 在支持原生按钮的 Chat 中，点进展总结末尾的 **给出下一步建议**。Chat 会结合最初目标、最新进展和约束，给出优先任务、验收标准和可审阅的指令草稿。 |
| 把指令发回 Codex | 对已启用续问的项目，核对目标和草稿后，点回复末尾的 **确认并发送给 Codex**。可以按返回的 turn ID 查看结果。 |

## 安装
最简单的办法，把这个仓库发给codex让他帮你装。
具体来说，需要 **Python 3.11+**、已登录的本机 Codex CLI，以及自己有权使用的 [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)。ChatGPT 账号需支持 [添加自定义 MCP 服务](https://developers.openai.com/api/docs/guides/custom-mcp-server)。

1. 在保存 Codex 会话的电脑上，从仓库选择 **Code → Download ZIP** 或克隆仓库。创建 Python 虚拟环境，激活后运行 `python -m pip install -r requirements.txt`。
2. 将 [config.example.json](config.example.json) 复制到用户目录的 `.config/codex-bridge/config.json`。可以填写项目名和实际工作目录的绝对路径，或将顶层的 `all_projects_read` 设为 `true`，启用当前 Codex 账号的全项目只读搜索。只使用全项目搜索时，可将 `projects` 设为 `{}`。项目的 `allow_followup` 默认是 `false`。若服务的 PATH 中没有 `codex`，将 `codex_binary` 设为可执行文件的绝对路径。运行 `python server/main.py --doctor` 检查能否看到会话。
3. 创建并启动自己的私有隧道。用官方 `tunnel-client help quickstart` 配置本地 stdio 服务，将虚拟环境的 Python 和 `server/main.py` 的绝对路径作为启动命令。
4. 在 ChatGPT 网页选择 **Plugins → Add custom MCP server → Tunnel**，选中自己的隧道，命名为 **Codex Bridge**。安装后用 `list_projects` 检查可用项目。开启了全项目只读搜索时，列表里会出现 `all-projects`。

这套服务按独立私用部署。每个人使用自己的 Codex 账号、桥接服务、私有隧道和运行密钥。安装所需的密钥只在自己的电脑配置。当前读取本机保存的会话，纯云端 Codex 会话仍从 Codex Cloud 打开。

也可以在 Codex 桌面端选择 **Work in → This computer**，把下载的 ZIP 附给本机 Codex，并请它按本节安装和验收。

已有安装可以更新代码、保留自己的配置和隧道，然后重启本机桥接服务并在 ChatGPT 插件设置点 **Manage app → Refresh tools**。如果旧 Chat 还在沿用之前的用法，可以在那个会话里重新提及一次 `@Codex Bridge`。

## 使用

1. 在 Chat 中启用 `@Codex Bridge`，说「读取我本机的『项目实验』会话，总结最新进展。请只查看记录」。
2. 点总结末尾的 **给出下一步建议**。Chat 会在当前对话生成建议和指令草稿。没有原生按钮时，也可以直接说「给出下一步建议」。查到同一会话后，下一轮可以直接说「查看最新进展」。
3. `all-projects` 只提供查询和读取。需要指挥 Codex 时，在本机配置里为具体项目开启 `allow_followup` 并重启桥接服务。核对目标会话和草稿，再点 **确认并发送给 Codex** 或用文字确认。当前版本支持向空闲的本机会话发续问。若送达状态不明，先检查目标会话历史再决定是否重发。

## 测试

在项目目录运行 `python tests/smoke.py`、`python tests/followup.py`。安装了 Node.js 可以运行 `node tests/next_step_widget.mjs`。测试使用隔离的模拟会话或回执。安装验收时，在自己的 Chat 中完成一次只读查看，并确认点击按钮后会生成建议草稿。
