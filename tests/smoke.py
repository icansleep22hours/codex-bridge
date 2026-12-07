"""End-to-end read tests with a real Codex CLI and synthetic local history."""

import asyncio
import datetime
import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_REPORT = "https://example.org/codex-bridge-test/report"
LONG_ANSWER = f"Synthetic answer [report]({PUBLIC_REPORT})\n" + "长" * 12500


class SyntheticThread:
    def __init__(self, store, cwd):
        self.id = str(uuid.uuid4())
        self.now = datetime.datetime.now(datetime.timezone.utc)
        day = store / "sessions" / self.now.strftime("%Y/%m/%d")
        day.mkdir(parents=True, exist_ok=True)
        timestamp = self.now.strftime("%Y-%m-%dT%H-%M-%S")
        self.path = day / f"rollout-{timestamp}-{self.id}.jsonl"
        self.append("session_meta", id=self.id, timestamp=self.now.isoformat(), cwd=str(cwd),
                    originator="codex_cli_rs", cli_version="0.172.0", source="cli", model_provider="openai")

    def append(self, record_type, **payload):
        with self.path.open("a", encoding="utf-8") as file:
            line = {"timestamp": self.now.isoformat(), "type": record_type, "payload": payload}
            file.write(json.dumps(line, ensure_ascii=False) + "\n")

    def turn(self, question, answer):
        ident = str(uuid.uuid4())
        self.append("event_msg", type="task_started", turn_id=ident, collaboration_mode_kind="default")
        self.append("event_msg", type="user_message", message=question, kind="plain")
        self.append("event_msg", type="agent_message", message=answer, phase="final_answer")
        self.append("event_msg", type="task_complete", turn_id=ident, last_agent_message=answer)
        return ident


async def smoke(home, codex):
    project = home / "project"
    other = home / "other"
    project.mkdir()
    other.mkdir()
    thread = SyntheticThread(home, project)
    unrelated = SyntheticThread(home, other)
    unrelated.turn("Private in another project", "Other project's answer")
    old = thread.turn("Training speed", "First answer")
    anchor = thread.turn("Training speed progress", LONG_ANSWER)
    config = home / "bridge.json"
    config.write_text(json.dumps({"codex_binary": codex, "all_projects_read": True, "projects": {
        "cellprompt": {"cwd": [str(project)]}, "other": {"cwd": [str(other)]}
    }}), encoding="utf-8")
    params = StdioServerParameters(
        command=sys.executable, args=[str(ROOT / "server" / "main.py")],
        env={"CODEX_BRIDGE_CONFIG": str(config), "CODEX_HOME": str(home)},
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as mcp:
            initialization = await mcp.initialize()
            assert "show_next_step_action" in initialization.instructions
            tools = await mcp.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "list_projects", "find_sessions", "read_history", "read_message",
                "get_session_status", "get_latest_result", "send_followup", "show_next_step_action",
            }
            action = next(tool for tool in tools.tools if tool.name == "show_next_step_action")
            assert action.annotations.readOnlyHint is True
            widget_uri = action.meta["ui"]["resourceUri"]
            for tool in tools.tools:
                if tool.name in {"read_history", "get_latest_result"}:
                    assert "ui" not in (tool.meta or {})
                    assert tool.annotations.readOnlyHint is True
            ui = (await mcp.read_resource(AnyUrl(widget_uri))).contents[0]
            assert ui.mimeType == "text/html;profile=mcp-app" and "给出下一步建议" in ui.text

            async def call(tool, **arguments):
                result = await mcp.call_tool(tool, arguments)
                assert not result.isError, result.content
                return result.structuredContent

            args = {"project": "cellprompt", "session": f"codex://threads/{thread.id}"}
            history = await call("read_history", limit=1, **args)
            assert [turn["turn_id"] for turn in history["turns"]] == [anchor]
            assert history["next_step_action"]["session"] == args["session"]
            older = await call("read_history", older_cursor=history["older_cursor"], **args)
            assert [turn["turn_id"] for turn in older["turns"]] == [old]
            assert "next_step_action" not in older
            listing = await call("find_sessions", project="cellprompt")
            assert [session["thread_id"] for session in listing["sessions"]] == [thread.id]
            projects = await call("list_projects")
            assert {"project": "all-projects", "allow_followup": False, "automatic": True} in projects["projects"]
            cross_project = await call("find_sessions")
            assert cross_project["project"] == "all-projects"
            assert {session["thread_id"] for session in cross_project["sessions"]} == {thread.id, unrelated.id}
            assert all(session["configured_projects"] for session in cross_project["sessions"])
            new_dir = home / "created-later"
            new_dir.mkdir()
            created_later = SyntheticThread(home, new_dir)
            new_turn = created_later.turn("A future Codex project", "Available on the next search")
            found = await call("find_sessions", project="all-projects")
            new_session = next(session for session in found["sessions"] if session["thread_id"] == created_later.id)
            assert not new_session["configured_projects"]
            new_args = {"project": "all-projects", "session": new_session["codex_link"]}
            assert (await call("get_latest_result", **new_args))["result_turn"]["turn_id"] == new_turn
            denied = await mcp.call_tool("send_followup", {
                **new_args, "message": "The aggregate scope must reject all writes.", "request_key": "all-projects-test",
            })
            assert denied.isError and "disabled" in denied.content[0].text, denied.content
            blocked = await mcp.call_tool("read_history", {"project": "cellprompt", "session": unrelated.id})
            assert blocked.isError and "unavailable" in blocked.content[0].text, blocked.content
            status = await call("get_session_status", **args)
            assert status["latest_turn"]["status"] == "completed"
            result = await call("get_latest_result", **args)
            assert result["result_turn"]["turn_id"] == anchor
            assert result["referenced_artifacts"] == [{"label": "report", "reference": PUBLIC_REPORT}]
            assert result["next_step_action"] == history["next_step_action"]
            supplementary = await call("get_latest_result", include_next_step=False, **args)
            assert "next_step_action" not in supplementary
            card = await call("show_next_step_action", summary="合成进展", **args)
            assert card["session"] == args["session"] and card["summary"] == "合成进展"
            blocked_card = await mcp.call_tool("show_next_step_action", {
                **args, "session": unrelated.id, "summary": "Other project",
            })
            assert blocked_card.isError
            message_id = result["answer"]["message_id"]
            segment_args = {**args, "turn_id": anchor, "message_id": message_id}
            first = await call("read_message", **segment_args)
            second = await call("read_message", offset=first["next_offset"], **segment_args)
            assert first["text"] + second["text"] == LONG_ANSWER and second["next_offset"] is None
            additions = [
                thread.turn("New question one", "New answer one"),
                thread.turn("New question two", "New answer two"),
                thread.turn("New question three", "New answer three"),
            ]
            page = await call("read_history", checkpoint=history["checkpoint"], limit=1, **args)
            assert page["includes_checkpoint_turn"] and page["turns"][0]["turn_id"] == anchor
            updates = [turn["turn_id"] for turn in page["turns"][1:]]
            for _ in range(4):
                if not page["more_updates"]:
                    break
                assert "next_step_action" not in page
                page = await call("read_history", checkpoint=page["checkpoint"], limit=1, **args)
                assert not page["includes_checkpoint_turn"]
                updates.extend(turn["turn_id"] for turn in page["turns"])
            assert updates == additions
            assert page["next_step_action"]["session"] == args["session"]
            stable = await call("read_history", checkpoint=page["checkpoint"], **args)
            assert not stable["more_updates"] and stable["turns"][0]["turn_id"] == additions[-1]
            assert stable["next_step_action"]["session"] == args["session"]
            blocked = await mcp.call_tool("send_followup", {
                **args, "message": "Do not submit from the read smoke test.", "request_key": "smoke-read-only"
            })
            assert blocked.isError and "disabled" in blocked.content[0].text, blocked.content


if __name__ == "__main__":
    binary = shutil.which("codex")
    if not binary:
        sys.exit("Install a Codex CLI with thread/turns/list support to run this test.")
    with tempfile.TemporaryDirectory(prefix="codex-bridge-smoke-") as directory:
        asyncio.run(smoke(Path(directory), binary))
    print("Passed: MCP discovery, scoped direct read and listing, older and incremental pagination, status, artifact references, long message retrieval, and read-only enforcement.")
