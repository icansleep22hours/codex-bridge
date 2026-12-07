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
    "When the user asks in Chat to retrieve or summarize the content, results, or latest progress "
    "of an identified Codex session, first collect and analyze the available evidence. Then call "
    "show_next_step_action once for that exact project and session, with a short factual summary "
    "of your analysis. Include it even if the session has no new updates. Skip the card for "
    "configuration checks, title/link-only lookups, explicit output-only formats, send confirmations, "
    "and when the user already asked for recommendations. The card's summary appears above its action. "
    "On a request for next-step recommendations, use the original goal, the user's intended outcome "
    "and constraints, and the latest verified progress from the same session. Give prioritized "
    "concrete actions, what would count as success, and a ready-to-review instruction draft. "
    "Generate recommendations in Chat. Only send a draft to Codex after separate authorization "
    "of the exact destination and text."
)

WIDGET_URI = "ui://codex-bridge/next-step-action.html"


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
        meta={"ui": {"resourceUri": WIDGET_URI, "visibility": ["model"]}},
    )
    async def show_next_step_action(
        ctx: Context,
        project: Annotated[str, Field(min_length=1, max_length=64)],
        session: Annotated[str, Field(min_length=1, max_length=128)],
        summary: Annotated[str, Field(min_length=1, max_length=1200)],
        archived: bool = False,
    ) -> dict[str, Any]:
        """After analyzing one Codex session's content or progress, use once to show a progress card with a 给出下一步建议 button. Pass the exact project and session just read and a concise factual summary in the user's language. The action drafts advice in the current Chat."""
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
