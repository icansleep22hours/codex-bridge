"""Check the write workflow with a simulated Codex App Server."""

import asyncio
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from app_server import BridgeError, TransportError
from bridge import Bridge


class SimulatedApp:
    def __init__(self, directory):
        self.thread = {
            "id": str(uuid.uuid4()), "cwd": directory,
            "status": {"type": "idle"}, "canAcceptDirectInput": True,
        }
        self.turn_id = str(uuid.uuid4())
        self.submitted = []
        self.lose_reply = False

    async def call(self, method, **params):
        if method == "thread/list":
            if self.thread["cwd"] not in params["cwd"]:
                return {"data": []}
            return {"data": [self.thread]}
        if method in {"thread/read", "thread/resume"}:
            assert params["threadId"] == self.thread["id"]
            return {"thread": self.thread}
        assert method == "turn/start"
        self.submitted.append(params)
        if self.lose_reply:
            raise TransportError("Synthetic disconnect.")
        return {"turn": {"id": self.turn_id}}


async def verify(root):
    app = SimulatedApp(str(root))
    projects = {"test": {"cwd": [str(root)], "allow_followup": True}}
    journal = root / "journal.sqlite3"
    bridge = Bridge(app, projects, journal)
    ident = app.thread["id"]

    async def resend(instance, message="Run the benchmark.", key="request-123"):
        return await instance.followup("test", ident, message, key)

    first, retry = await asyncio.gather(resend(bridge), resend(bridge))
    assert first == retry
    assert first["status"] == "accepted" and first["turn_id"] == app.turn_id
    assert len(app.submitted) == 1
    assert app.submitted[0]["input"][0]["text"] == "Run the benchmark."
    assert await resend(Bridge(app, projects, journal)) == first
    try:
        await resend(bridge, "Changed instruction.")
    except BridgeError as error:
        assert "different follow-up" in str(error)
    else:
        raise AssertionError("The request key must be bound to the original instruction.")

    app.thread["status"]["type"] = "active"
    try:
        await resend(bridge, key="active-test-1")
    except BridgeError as error:
        assert "active turn" in str(error)
    else:
        raise AssertionError("A visible active turn must not be steered.")
    assert len(app.submitted) == 1

    app.thread["status"]["type"] = "idle"
    app.lose_reply = True
    unknown = await resend(bridge, key="lost-reply-123")
    assert unknown["status"] == "delivery_unknown"
    assert await resend(Bridge(app, projects, journal), key="lost-reply-123") == unknown
    assert len(app.submitted) == 2


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="codex-bridge-write-") as directory:
        asyncio.run(verify(Path(directory)))
    print("Passed: native turn ID handling, concurrent retry, recovery across restarts, active-turn check, and unresolved delivery.")
