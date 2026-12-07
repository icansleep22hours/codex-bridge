"""The read-only recommendation action for ChatGPT progress summaries."""

from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app_server import BridgeError
from bridge import describe_thread


NEXT_STEP_INSTRUCTIONS = (
    "When finding an unbound Codex session by title without a known project, use find_sessions "
    "with all-projects if list_projects includes it. Also try it if a named project has no match. "
    "If needed, search archived sessions too. Use the returned exact session link. All-projects "
    "is read-only. For a follow-up, use a matching configured project with permission. "
    "In a Chat that has an identified Codex session, requests such as 最新进展, 查看最新进展, "
    "or any progress or result summary require a fresh read of that session. Use get_latest_result "
    "or read_history for the primary progress read. In ChatGPT, summarize the results in the reply "
    "and place the native 给出下一步建议 button at the end when the host supports native reply "
    "buttons. Its click sends a request for advice to the same Chat using the exact project and "
    "session. Call show_next_step_action only if the user explicitly requests a plugin card. "
    "On a request for next-step recommendations, use the original goal, the user's intended outcome "
    "and constraints, and the latest verified progress from the same session. Give prioritized "
    "concrete actions, what would count as success, and a ready-to-review instruction draft. "
    "If a complete draft is ready for the user to review and send, put the native 确认并发送给 Codex "
    "button at the end of the advice reply. Bind it to the exact draft and destination. Only send "
    "after the user confirms that draft and destination."
)

WIDGET_URI = "ui://codex-bridge/next-step-action.html"
WIDGET_META = {"ui": {"resourceUri": WIDGET_URI, "visibility": ["model"]}}


def add_progress_action(result: dict[str, Any], project: str, archived: bool, include: bool) -> dict[str, Any]:
    if include:
        session = result["session"]
        result["next_step_action"] = {
            "project": project,
            "session": session["codex_link"],
            "title": session["title"],
            "archived": archived,
        }
    return result


def register_next_step(server: FastMCP):
    @server.resource(
        WIDGET_URI,
        name="Codex Bridge progress action",
        description="Show a Codex progress summary with a 给出下一步建议 button.",
        mime_type="text/html;profile=mcp-app",
        meta={"ui": {"prefersBorder": True, "csp": {"connectDomains": [], "resourceDomains": []}}},
    )
    def next_step_widget() -> str:
        return Path(__file__).with_name("next_step.html").read_text(encoding="utf-8")

    @server.tool(
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
        meta=WIDGET_META,
    )
    async def show_next_step_action(
        ctx: Context,
        project: Annotated[str, Field(min_length=1, max_length=64)],
        session: Annotated[str, Field(min_length=1, max_length=128)],
        summary: Annotated[str, Field(min_length=1, max_length=1200)],
        archived: bool = False,
    ) -> dict[str, Any]:
        """Show a legacy 给出下一步建议 plugin card when the user explicitly asks for a plugin card. Pass the exact session and a concise factual summary in the user's language. The action drafts advice in the current Chat."""
        bridge = ctx.request_context.lifespan_context
        if not summary.strip():
            raise ToolError("Summarize the verified progress before showing the recommendation action.")
        try:
            thread = await bridge.visible_thread(project, session, archived)
        except BridgeError as error:
            raise ToolError(str(error)) from None
        info = describe_thread(thread)
        return {
            "project": project,
            "session": info["codex_link"],
            "title": info["title"],
            "summary": summary.strip(),
            "archived": archived,
        }
