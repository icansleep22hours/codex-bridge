"""Client for Codex App Server's line-delimited stdio protocol."""

import asyncio
import contextlib
import itertools
import json
import os


class BridgeError(RuntimeError):
    """An error that can safely be shown to the caller."""


class TransportError(BridgeError):
    """The result of a request could not be verified."""


class RpcError(BridgeError):
    def __init__(self, method, error):
        self.code = error.get("code")
        super().__init__(f"Codex declined {method} (RPC {self.code}).")


class AppServer:
    def __init__(self, command, timeout=30):
        self.command = command
        self.timeout = timeout
        self.process = None
        self.reader = None
        self.pending = {}
        self.request_ids = itertools.count(1)
        self.start_lock = asyncio.Lock()

    async def start(self):
        async with self.start_lock:
            if self.process and self.process.returncode is None and not self.reader.done():
                return
            await self.close()
            child_env = os.environ.copy()
            child_env.pop("CONTROL_PLANE_API_KEY", None)
            child_env.pop("OPENAI_ADMIN_KEY", None)
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *self.command,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=child_env,
                    limit=32 * 1024 * 1024,
                )
            except OSError as error:
                raise TransportError("Could not launch Codex App Server. Check the CLI path and transport in the bridge config.") from error
            self.reader = asyncio.create_task(self._read(self.process))
            try:
                await self._request("initialize", {
                    "clientInfo": {"name": "codex_bridge", "title": "Codex Bridge", "version": "0.1.0"},
                    "capabilities": {"experimentalApi": True},
                })
                await self._write(self.process, {"method": "initialized"})
            except BaseException:
                await self.close()
                raise

    @staticmethod
    async def _write(process, data):
        try:
            process.stdin.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionError, OSError) as error:
            raise TransportError("Codex App Server disconnected.") from error

    async def _read(self, process):
        try:
            while line := await process.stdout.readline():
                message = json.loads(line)
                message_id = message.get("id")
                if message_id is None:
                    continue
                if "method" in message:
                    await self._write(process, {
                        "id": message_id,
                        "error": {"code": -32601, "message": "This bridge does not handle Codex approval or input requests."},
                    })
                    continue
                waiter = self.pending.get(message_id)
                if waiter and not waiter.done():
                    waiter.set_result(message)
        except (ValueError, AttributeError, OSError, TransportError):
            return
        finally:
            for waiter in self.pending.values():
                if not waiter.done():
                    waiter.set_exception(TransportError("Codex App Server stopped sending protocol messages."))

    async def _request(self, method, params):
        request_id = next(self.request_ids)
        waiter = asyncio.get_running_loop().create_future()
        self.pending[request_id] = waiter
        try:
            async with asyncio.timeout(self.timeout):
                await self._write(self.process, {"id": request_id, "method": method, "params": params})
                reply = await waiter
            if "error" in reply:
                raise RpcError(method, reply["error"])
            return reply["result"]
        except TimeoutError as error:
            raise TransportError(f"Timed out waiting for Codex to acknowledge {method}.") from error
        finally:
            self.pending.pop(request_id, None)
            if not waiter.done():
                waiter.cancel()
            elif not waiter.cancelled():
                waiter.exception()

    async def call(self, method, **params):
        await self.start()
        return await self._request(method, params)

    async def close(self):
        process, reader = self.process, self.reader
        self.process = self.reader = None
        if reader:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader
        if process and process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=3)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
