"""Project scoping and user-facing views over Codex's persisted history."""

import asyncio
import base64
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from app_server import AppServer, BridgeError, RpcError, TransportError


TEXT_PREVIEW = 2400
RESULT_PREVIEW = 10000
SOURCE_KINDS = ["cli", "vscode", "exec", "appServer", "unknown"]
ALL_PROJECTS = "all-projects"


def path_key(path):
    return os.path.normcase(os.path.normpath(path)) if isinstance(path, str) else None


def thread_id(value):
    if value.startswith("codex://threads/"):
        value = value.removeprefix("codex://threads/")
    try:
        parsed = uuid.UUID(value)
        if str(parsed) != value.lower():
            raise ValueError
    except ValueError as error:
        raise BridgeError("Use the exact UUID or codex://threads/<UUID> returned by Codex Bridge.") from error
    return str(parsed)


def shorten(value, limit):
    return value[:limit] if isinstance(value, str) else None


def describe_thread(thread):
    return {
        "thread_id": thread["id"],
        "codex_link": f"codex://threads/{thread['id']}",
        "title": shorten(thread.get("name"), 500),
        "preview": shorten(thread.get("preview"), 500),
        "updated_at_unix": thread.get("updatedAt"),
        "runtime_status": thread.get("status"),
    }


def user_visible_text(item):
    if item.get("type") == "agentMessage":
        return "assistant", item.get("text", ""), item.get("phase")
    if item.get("type") == "userMessage":
        text = "\n".join(part["text"] for part in item.get("content", [])
                         if part.get("type") == "text")
        return "user", text, None
    return None


def describe_message(item, limit):
    visible = user_visible_text(item)
    if not visible:
        return None
    role, body, phase = visible
    return {
        "message_id": item["id"],
        "role": role,
        "phase": phase,
        "text": body[:limit],
        "length": len(body),
    }


def describe_turn(turn, include_messages=True):
    details = {"turn_id": turn["id"], "status": turn.get("status")}
    if isinstance(turn.get("error"), dict):
        details["error"] = shorten(turn["error"].get("message"), 400)
    if include_messages:
        transcript = []
        remaining = 2 * TEXT_PREVIEW
        for item in turn.get("items", []):
            message = describe_message(item, min(remaining, TEXT_PREVIEW))
            if message:
                transcript.append(message)
                remaining -= len(message["text"])
        details["messages"] = transcript
    return details


def artifacts_in(text):
    links = {}
    for label, url in re.findall(r"\[([^\]\n]+)\]\(([^\s()]+)\)", text):
        if url.startswith(("https://", "sandbox:/", "codex://threads/")):
            links.setdefault(url, label[:200])
    for url in re.findall(r"https://[^\s<>\[\]()\x60]+", text):
        url = url.rstrip(".,;。；")
        try:
            if urlsplit(url).hostname:
                links.setdefault(url, url[:200])
        except ValueError:
            continue
    return [{"label": label, "reference": url} for url, label in list(links.items())[:30]]


class Bridge:
    def __init__(self, app, projects, journal, *, all_projects_read=False):
        self.app = app
        self.projects = projects
        self.journal = journal
        self.all_projects_read = all_projects_read
        self.write_lock = asyncio.Lock()

    @classmethod
    def from_config(cls, config_path):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            all_projects_read = config.get("all_projects_read", False)
            projects = config.get("projects", {})
            if type(all_projects_read) is not bool or not isinstance(projects, dict):
                raise ValueError
            if not projects and not all_projects_read:
                raise ValueError
            if all_projects_read and ALL_PROJECTS in projects:
                raise ValueError
            for key, project in projects.items():
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", key):
                    raise ValueError
                paths = project["cwd"]
                if not isinstance(paths, list) or not paths or not all(
                    isinstance(path, str) and os.path.isabs(path) for path in paths
                ):
                    raise ValueError
                if type(project.get("allow_followup", False)) is not bool:
                    raise ValueError
            binary = config.get("codex_binary", "codex")
            if not isinstance(binary, str) or not binary:
                raise ValueError
            socket = config.get("app_server_socket")
            if socket is not None and not (isinstance(socket, str) and os.path.isabs(socket)):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise BridgeError(
                "Configure Codex Bridge with an existing JSON config and absolute project directories. See README.md."
            ) from error
        command = [binary, "app-server", "--listen", "stdio://"]
        if socket:
            command = [binary, "app-server", "proxy", "--sock", socket]
        return cls(AppServer(command), projects, config_path.with_name("followups.sqlite3"),
                   all_projects_read=all_projects_read)

    def project(self, key):
        if key == ALL_PROJECTS and self.all_projects_read:
            return {"allow_followup": False}
        if key not in self.projects:
            raise BridgeError("Unknown project. Use list_projects to see the project keys configured on this host.")
        return self.projects[key]

    def configured_projects_for(self, thread):
        cwd = path_key(thread.get("cwd"))
        return [{"project": key, "allow_followup": config.get("allow_followup", False)}
                for key, config in self.projects.items()
                if cwd in {path_key(path) for path in config["cwd"]}]

    async def sessions(self, project, *, query=None, cursor=None, limit=12, archived=False, included=None):
        scope = self.project(project)
        params = {
            "currentAccountOnly": True,
            "sortKey": "updated_at",
            "sourceKinds": SOURCE_KINDS,
            "archived": archived,
            "limit": limit,
        }
        paths = scope.get("cwd")
        if paths is not None:
            params["cwd"] = paths
        for key, value in (("searchTerm", query), ("cursor", cursor), ("includedThreadIds", included)):
            if value is not None:
                params[key] = value
        page = await self.app.call("thread/list", **params)
        threads = page["data"]
        if paths is not None:
            allowed = {path_key(path) for path in paths}
            threads = [thread for thread in threads if path_key(thread.get("cwd")) in allowed]
        return threads, page.get("nextCursor")

    async def visible_thread(self, project, reference, archived=False):
        ident = thread_id(reference)
        listed, _ = await self.sessions(project, included=[ident], limit=1, archived=archived)
        if not listed or listed[0].get("id") != ident:
            raise BridgeError("Session is unavailable in this project and archive selection on the connected Codex host.")
        result = await self.app.call("thread/read", threadId=ident, includeTurns=False)
        thread = result["thread"]
        paths = self.project(project).get("cwd")
        if thread.get("id") != ident or (
            paths is not None and path_key(thread.get("cwd")) not in {path_key(path) for path in paths}
        ):
            raise BridgeError("Session is unavailable in this project.")
        return thread

    @staticmethod
    def pack_cursor(ident, kind, native):
        if native is not None:
            payload = json.dumps([ident, kind, native], separators=(",", ":")).encode()
            return base64.urlsafe_b64encode(payload).decode()

    @staticmethod
    def unpack_cursor(value, ident, *kinds):
        try:
            payload = base64.b64decode(value, altchars=b"-_", validate=True)
            owner, purpose, cursor = json.loads(payload)
            if owner != ident or purpose not in kinds or not isinstance(cursor, str):
                raise ValueError
        except (TypeError, ValueError) as error:
            raise BridgeError("Use the cursor returned for this session and this pagination direction.") from error
        return purpose, cursor

    async def turns(self, ident, limit, direction="desc", cursor=None, items="full"):
        params = {"threadId": ident, "limit": limit, "sortDirection": direction, "itemsView": items}
        if cursor is not None:
            params["cursor"] = cursor
        return await self.app.call("thread/turns/list", **params)

    async def history(self, project, reference, limit, older_cursor, checkpoint, archived):
        thread = await self.visible_thread(project, reference, archived)
        ident = thread["id"]
        if older_cursor and checkpoint:
            raise BridgeError("Pass either an older cursor or an update checkpoint.")
        if checkpoint:
            purpose, cursor = self.unpack_cursor(checkpoint, ident, "updates", "updates-next")
            inclusive = purpose == "updates"
            page = await self.turns(ident, limit + int(inclusive), direction="asc", cursor=cursor)
            turns = page["data"]
            next_checkpoint, more = await self.update_checkpoint(ident, turns, checkpoint, page.get("nextCursor"))
            return {
                "session": describe_thread(thread),
                "turns": [describe_turn(turn) for turn in turns],
                "includes_checkpoint_turn": inclusive and bool(turns),
                "checkpoint": next_checkpoint,
                "more_updates": more,
            }
        cursor = self.unpack_cursor(older_cursor, ident, "older")[1] if older_cursor else None
        page = await self.turns(ident, limit, cursor=cursor)
        return {
            "session": describe_thread(thread),
            "turns": [describe_turn(turn) for turn in reversed(page["data"])],
            "older_cursor": self.pack_cursor(ident, "older", page.get("nextCursor")),
            "checkpoint": None if older_cursor else self.pack_cursor(ident, "updates", page.get("backwardsCursor")),
        }

    async def update_checkpoint(self, ident, turns, previous, forward_cursor):
        if forward_cursor:
            return self.pack_cursor(ident, "updates-next", forward_cursor), True
        if not turns:
            return previous, False
        latest = await self.turns(ident, 1, items="notLoaded")
        if latest["data"] and latest["data"][0]["id"] == turns[-1]["id"]:
            return self.pack_cursor(ident, "updates", latest.get("backwardsCursor")) or previous, False
        return previous, True

    async def message(self, project, reference, turn, message, offset, archived):
        thread = await self.visible_thread(project, reference, archived)
        ident = thread["id"]
        items = await self.turn_items(ident, turn)
        for item in items:
            visible = user_visible_text(item)
            if item.get("id") != message or visible is None:
                continue
            info = describe_message(item, 0)
            body = visible[1]
            info["text"] = body[offset:offset + RESULT_PREVIEW]
            info["offset"] = offset
            stop = offset + len(info["text"])
            info["next_offset"] = stop if stop < len(body) else None
            return info
        raise BridgeError("No visible message with that ID was found in the supplied turn.")

    async def turn_items(self, ident, turn_id):
        cursor = None
        items = []
        try:
            while True:
                page = await self.app.call("thread/items/list", threadId=ident, turnId=turn_id, limit=50, cursor=cursor)
                items.extend(row["item"] for row in page["data"])
                cursor = page.get("nextCursor")
                if not cursor:
                    return items
        except RpcError as error:
            if error.code != -32601:
                raise
        cursor = None
        while True:
            page = await self.turns(ident, 5, cursor=cursor)
            for turn in page["data"]:
                if turn["id"] == turn_id:
                    return turn.get("items", [])
            cursor = page.get("nextCursor")
            if not cursor:
                return []

    async def latest_result(self, project, reference, archived, turn_id=None):
        thread = await self.visible_thread(project, reference, archived)
        ident = thread["id"]
        cursor, latest = None, None
        pages = 0
        while turn_id or pages < 5:
            page = await self.turns(ident, 6, cursor=cursor)
            pages += 1
            for turn in page["data"]:
                latest = latest or describe_turn(turn, False)
                if turn_id and turn["id"] != turn_id:
                    continue
                answers = [
                    item for item in turn.get("items", [])
                    if item.get("type") == "agentMessage" and item.get("text", "").strip()
                ]
                explicit = [item for item in answers if item.get("phase") == "final_answer"]
                legacy = [item for item in answers if not item.get("phase")]
                finals = explicit or legacy
                if finals and turn.get("status") == "completed":
                    answer = finals[-1]
                    return {"session": describe_thread(thread), "latest_turn": latest,
                            "result_turn": describe_turn(turn, False),
                            "answer": describe_message(answer, RESULT_PREVIEW),
                            "referenced_artifacts": artifacts_in(answer["text"])}
                if turn_id:
                    return {"session": describe_thread(thread), "latest_turn": latest,
                            "result_turn": describe_turn(turn, False), "answer": None}
            cursor = page.get("nextCursor")
            if not cursor:
                break
        return {"session": describe_thread(thread), "latest_turn": latest, "answer": None,
                "searched_recent_turns_only": bool(cursor)}

    def journal_entry(self, project, key, digest, payload=None):
        try:
            with closing(sqlite3.connect(self.journal, timeout=5)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS submissions (project TEXT, request_key TEXT, "
                           "digest TEXT NOT NULL, outcome TEXT NOT NULL, PRIMARY KEY(project, request_key))")
                if payload is not None:
                    db.execute("INSERT OR IGNORE INTO submissions VALUES (?, ?, ?, ?)",
                               (project, key, digest, json.dumps(payload)))
                    inserted = db.execute("SELECT changes()").fetchone()[0]
                else:
                    inserted = 0
                previous = db.execute("SELECT digest, outcome FROM submissions WHERE project=? AND request_key=?",
                                      (project, key)).fetchone()
        except sqlite3.Error as error:
            raise BridgeError("The local follow-up journal is unavailable. Check that the config directory is writable.") from error
        if previous and previous[0] != digest:
            raise BridgeError("This request key is already reserved for different follow-up instructions.")
        return json.loads(previous[1]) if previous and not inserted else None

    def finish_submission(self, project, request_key, outcome):
        with closing(sqlite3.connect(self.journal, timeout=5)) as db, db:
            db.execute("UPDATE submissions SET outcome=? WHERE project=? AND request_key=?",
                       (json.dumps(outcome), project, request_key))

    async def followup(self, project, reference, message, request_key):
        if not self.project(project).get("allow_followup"):
            raise BridgeError("Follow-ups are disabled for this project in the local bridge configuration.")
        ident = thread_id(reference)
        digest = hashlib.sha256(json.dumps([ident, message], ensure_ascii=False).encode()).hexdigest()
        async with self.write_lock:
            previous = self.journal_entry(project, request_key, digest)
            if previous:
                return previous
            thread = await self.visible_thread(project, ident)
            if thread["id"] != ident:
                raise BridgeError("Codex returned an unexpected thread ID.")
            if thread.get("canAcceptDirectInput") is False:
                raise BridgeError("Codex reports that this session cannot accept direct input.")
            if (thread.get("status") or {}).get("type") == "active":
                raise BridgeError("This session has an active turn. Check its status after the turn finishes.")
            resumed = await self.app.call("thread/resume", threadId=ident, excludeTurns=True)
            if (resumed["thread"].get("status") or {}).get("type") == "active":
                raise BridgeError("This session became active before the follow-up was sent.")
            base = {"thread_id": ident, "request_key": request_key}
            uncertain = {**base, "status": "delivery_unknown",
                         "detail": "Read the latest history before attempting another submission."}
            previous = self.journal_entry(project, request_key, digest, uncertain)
            if previous:
                return previous
            try:
                client_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"codex-bridge:{project}:{request_key}"))
                reply = await self.app.call("turn/start", threadId=ident, clientUserMessageId=client_id,
                                            input=[{"type": "text", "text": message, "text_elements": []}])
                outcome = {**base, "status": "accepted", "turn_id": reply["turn"]["id"]}
            except RpcError as error:
                outcome = {**base, "status": "rejected", "detail": str(error)}
            except (TransportError, KeyError, TypeError):
                return uncertain
            try:
                self.finish_submission(project, request_key, outcome)
            except sqlite3.Error:
                outcome["journal_update_pending"] = True
            return outcome
