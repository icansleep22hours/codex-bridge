# Codex Bridge

[中文文档](README.md) · English

**I wanted Codex to explain its work in plain English. Chat was already pretty good at that.**

**Talk it through in Chat. Let Codex handle the code.** You can see what Codex did, figure out what's next, and send instructions back to the original Codex session after you've approved them, all from one ChatGPT conversation.

## Why I built it

When a project gets complicated, I like to talk it through with Chat first. It helps me put fuzzy ideas into words and boil a pile of background, experiment results, and constraints down to a few decisions I actually need to make. I also find it a bit more flexible when I'm still figuring things out. When it's time to change code, run tests, or check that I can reproduce a result, I hand the work to Codex.

Getting the two to talk to each other was the part that drove me nuts. Codex reports can be a slog. They often jump straight into implementation details, and by the end I'm still trying to figure out what actually changed, why, and what to do next. I used to paste the report into Chat, ask it to explain what happened, talk through the next move, then paste the instructions back into Codex. Every round meant copying things back and forth and double-checking that I hadn't dropped a constraint or pasted into the wrong chat. It got old fast. So I built this plugin.

**Codex Bridge takes the copy-pasting out of it.** Chat pulls up the Codex session you point it at, makes sense of the progress based on the goals you've already discussed, and helps you work out the next step. Once you've checked the plan, you can ask Chat to send the instructions right back to that same Codex session. It feels a bit like using Gemini to think things through and then tell GPT what to do. With Chat and Codex doing both jobs inside ChatGPT, you save yourself a separate Gemini subscription.

If you've ever read a Codex update and thought, “Can someone translate this into human?”, I hope this makes things a little easier. If it helps, give the repo a ⭐!

## What it does

| Feature | How it works |
| --- | --- |
| Find the original session | Search by project and title, or provide a `codex://threads/…` link. |
| Read progress | Check history, status, the latest result, and updates since a previous check. |
| Suggest the next step | Click the recommendation button in the progress card. Chat uses your original goal, the latest progress, and your constraints to propose a task, acceptance criteria, and an instruction draft. |
| Send instructions back | In a project with follow-ups enabled, review and approve the destination and text. Use the returned turn ID to check the result. |

## Install

You need **Python 3.11+**, a signed-in local Codex CLI, and access to a [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Your ChatGPT account needs permission to [add custom MCP servers](https://developers.openai.com/api/docs/guides/custom-mcp-server).

1. On the computer that stores your Codex sessions, clone this repository or select **Code → Download ZIP**. Create and activate a Python virtual environment, then run `python -m pip install -r requirements.txt`.
2. Copy [config.example.json](config.example.json) to `.config/codex-bridge/config.json` in your user directory. Set your project name and the session's actual absolute working directory. Keep `allow_followup: false` for the first test. If the service cannot find `codex` on its PATH, set `codex_binary` to the executable's absolute path. Run `python server/main.py --doctor` to check session visibility.
3. Create and start your own private tunnel. Use the official `tunnel-client help quickstart` to set up a local stdio service. Use the virtual environment's Python executable and the absolute path to `server/main.py` as the launch command.
4. On the ChatGPT website, choose **Plugins → Add custom MCP server → Tunnel**, select your tunnel, and name it **Codex Bridge**. If the button tool is missing, go to the plugin settings and select **Manage app → Refresh tools**.

Deploy one private bridge per user. Each user supplies their own Codex account, local service, private tunnel, and runtime key. Configure credentials on your own computer. The bridge reads locally stored sessions. Cloud-only sessions remain available in Codex Cloud.

For a guided setup, select **Work in → This computer** in the Codex desktop app, attach the source ZIP, and ask Codex to install and verify the bridge using these steps.

## Use

1. Enable `@Codex Bridge` in Chat and ask: “Read my local Codex session called Project Experiment and summarize the latest progress. Keep this read-only.”
2. Click the **next-step recommendation** button in the progress card. Chat generates the advice and a draft in the current conversation. You can also ask what changed since your last check.
3. To send follow-ups, enable `allow_followup` for that project and restart your local bridge. Review the draft and destination, then confirm sending. This release supports follow-ups to idle local sessions. If delivery is uncertain, check the session history before resending.

## Test

Run `python tests/smoke.py` and `python tests/followup.py` from the project directory. If you have Node.js, also run `node tests/next_step_widget.mjs`. These tests use isolated synthetic sessions or simulated receipts. To verify an installation, run a read-only progress check in your own Chat and confirm that clicking the button produces an instruction draft.
