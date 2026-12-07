# Codex Bridge

[中文文档](README.md) · English

**Talk through the work in Chat. Build and test it in Codex.** Use one ChatGPT conversation to see what Codex did, decide what to do next, and send approved instructions back to the same Codex session.

## Why I built it

On complex projects, Chat is where I prefer to think out loud. It helps me explain what I want and turn scattered context, experiment results, and constraints into decisions. When it's time to change code, run tests, or verify a reproduction, Codex is where I prefer to do the work.

The handoff was the hard part. Codex reports often start at the implementation level. I still have to translate them into answers to practical questions. What changed? Why? What should happen next? I used to paste those reports into Chat, discuss the next move there, and paste the resulting instructions back into Codex. Every round meant moving context by hand and checking that the instructions landed in the right session.

**Codex Bridge handles that handoff.** Chat reads the selected Codex session, explains what happened in the context of your original goal, and drafts the next instruction. Once you approve it, the instruction can go back to the same session. The workflow feels a bit like using Gemini to think through a task and direct GPT. Here, Chat and Codex work together inside ChatGPT, saving a separate Gemini subscription for this workflow.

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
