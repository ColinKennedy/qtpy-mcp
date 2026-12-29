"""Routing of MCP tool calls to one of possibly many running Qt apps."""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time
from collections.abc import Callable

from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp import registry
from qtpy_mcp.json_types import as_json_object
from qtpy_mcp.reply_types import (
    InstanceDescription,
)
from qtpy_mcp.server import config
from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError

__all__ = ["InstanceError", "InstanceManager"]

logger = logging.getLogger("qtpy_mcp.server.instances")

_NONE_HELP = (
    "No running Qt app with the qtpy-mcp probe was found. Start the app with "
    "QTPY_MCP_PROBE=1, or call `qtpy_mcp.probe.install()` inside it (Houdini, Blender, "
    "Maya, ...), then try again."
)


class InstanceError(ToolError):
    """A routing problem the model/user can fix (none running, ambiguous, ...)."""


class InstanceManager:
    """Finds live probes, remembers a default, and caches one connection per probe.

    If ``QTPY_MCP_PORT`` is set the registry is bypassed and that single probe is used
    (the pre-multi-instance behaviour); ``QTPY_MCP_TOKEN`` supplies its auth token.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Manage probe connections, optionally fixed to one instance."""
        self._clock = clock
        self._last_used: dict[str, float] = {}
        self._processes: dict[str, subprocess.Popen[bytes]] = {}
        self._clients: dict[str, ProbeClient] = {}
        self._connect_locks: dict[str, asyncio.Lock] = {}
        self._selected: str | None = None
        self._fixed: registry.InstanceInfo | None = None
        port = os.environ.get("QTPY_MCP_PORT")

        if port and int(port) > 0:
            host = os.environ.get("QTPY_MCP_HOST", "127.0.0.1")

            if not registry.is_loopback(host):
                raise ValueError(
                    f"QTPY_MCP_HOST={host!r} is not a loopback address; the probe token would "
                    "be sent over the network. Use an SSH tunnel to a local port instead."
                )

            supplied = os.environ.get(registry.ENV_TOKEN, "")

            if 0 < len(supplied) < registry.MIN_TOKEN_LENGTH:
                raise ValueError(
                    f"{registry.ENV_TOKEN} is shorter than {registry.MIN_TOKEN_LENGTH} characters. "
                    "The probe ignores such a token and makes a random one, so the server could "
                    "never authenticate. Use a longer token on both sides."
                )

            self._fixed = registry.InstanceInfo(
                id="manual",
                name="manual",
                pid=0,
                port=int(port),
                host=host,
                token=os.environ.get("QTPY_MCP_TOKEN", ""),
            )

    async def live(self) -> list[registry.InstanceInfo]:
        """Return the running instances."""
        if self._fixed is not None:
            return [self._fixed]

        # A healthy RPC socket already establishes reachability. Reopening one for every
        # request can exhaust Windows' local endpoints during sustained traffic.
        connected = {
            instance_id: client.endpoint
            for instance_id, client in self._clients.items()
            if client.connected
        }

        return await asyncio.to_thread(registry.list_instances, connected=connected)

    async def titles(self, live: list[registry.InstanceInfo]) -> dict[str, list[str]]:
        """Visible top-level window titles per instance id (best effort, in parallel)."""

        async def one(info: registry.InstanceInfo) -> tuple[str, list[str]]:
            try:
                client = await self.client(info.id)
                data = await asyncio.wait_for(client.call("instance_info"), timeout=2)

                return info.id, [str(t) for t in data.get("windows", []) if t]
            except (InstanceError, ProbeConnectionError, TimeoutError, ValueError):
                return info.id, []

        return dict(await asyncio.gather(*(one(i) for i in live)))

    async def _listing(self, items: list[registry.InstanceInfo]) -> str:
        titles = await self.titles(items)
        lines = []

        for i in items:
            shown = "; ".join(titles.get(i.id, [])[:4])
            lines.append(f"  - {_describe(i)}" + (f" windows: {shown}" if shown else ""))

        return "\n".join(lines)

    async def match(
        self, live: list[registry.InstanceInfo], query: str | int
    ) -> list[registry.InstanceInfo]:
        """Instances a free-form reference points at.

        Accepts an id, a pid (``1252151`` or ``pid:1252151``), a name (``houdini``), an id
        prefix, or words from a window title (``PIPE-1234``, ``houdini PIPE-1234``).
        """
        q = str(query).strip()

        for prefix in ("pid:", "pid=", "pid "):
            if q.lower().startswith(prefix):
                q = q[len(prefix) :].strip()

        hits = registry.match_instance(live, q)

        if hits:
            return hits

        tokens = [t.casefold() for t in q.split() if t]

        if not tokens:
            return []

        titles = await self.titles(live)
        matched: list[registry.InstanceInfo] = []

        for info in live:
            hay = " ".join([info.id, info.name, str(info.pid), *titles.get(info.id, [])]).casefold()

            if all(t in hay for t in tokens):
                matched.append(info)

        if len(matched) > 1:  # prefer windows whose title *starts with* the reference
            starts = [
                i
                for i in matched
                if any(t.casefold().startswith(q.casefold()) for t in titles.get(i.id, []))
            ]

            if starts:
                return starts

        return matched

    async def resolve(self, instance: str | int | None = None) -> registry.InstanceInfo:
        """Pick the target app: explicit reference > selected default > the only one."""
        live = await self.live()

        # An empty string is a value of its own here, not the same as None.
        if instance is not None and str(instance).strip():  # colint: ignore[API-006]
            hits = await self.match(live, instance)

            if not hits:
                raise InstanceError(
                    f"No running instance matches {str(instance)!r}."
                    + (f" Running:\n{await self._listing(live)}" if live else f" {_NONE_HELP}")
                )

            if len(hits) > 1:
                raise InstanceError(
                    f"{str(instance)!r} is ambiguous; use the pid or full id:\n"
                    f"{await self._listing(hits)}"
                )

            return hits[0]

        if self._selected is not None:
            chosen = [i for i in live if i.id == self._selected]

            if chosen:
                return chosen[0]

            self._selected = None  # it exited; fall through to normal resolution

        default = config.current().instance

        if default:
            hits = await self.match(live, default)

            if len(hits) == 1:
                return hits[0]

            if len(hits) > 1:
                raise InstanceError(
                    f"The configured default instance {default!r} is ambiguous:\n"
                    f"{await self._listing(hits)}"
                )

            logger.info("configured default instance %r is not running", default)

        if not live:
            raise InstanceError(_NONE_HELP)

        if len(live) > 1:
            raise InstanceError(
                f"{len(live)} Qt apps are running; say which one with the `instance` "
                f"argument (pid, id or a window title) or call qt_select_instance:\n"
                f"{await self._listing(live)}"
            )

        return live[0]

    def select(self, info: registry.InstanceInfo) -> None:
        """Make an instance the default target."""
        self._selected = info.id

    @property
    def selected(self) -> str | None:
        """Return the id of the selected instance, if any."""
        return self._selected

    async def client(self, instance: str | int | None = None) -> ProbeClient:
        """A connected client for the resolved instance (reconnects if it dropped)."""
        info = await self.resolve(instance)
        self._last_used[info.id] = self._clock()
        # One lock per app: calls to the same app that start together must share one
        # connection, while connecting to different apps never waits on each other.
        lock = self._connect_locks.setdefault(info.id, asyncio.Lock())

        async with lock:
            client = self._clients.get(info.id)

            if client is None or (client.port != info.port):
                client = ProbeClient(host=info.host, port=info.port, token=info.token)
                self._clients[info.id] = client

            if not client.connected:
                try:
                    await client.connect(retries=2, delay=0.3)
                except ProbeConnectionError as exc:
                    self._clients.pop(info.id, None)

                    raise InstanceError(f"Could not reach {info.id}: {exc}") from exc

            return client

    def id_for_port(self, port: int) -> str:
        """Id of the instance whose probe listens on ``port`` ('' if not connected)."""
        for instance_id, client in self._clients.items():
            if client.port == port:
                return instance_id

        return ""  # colint: ignore[API-004]

    def adopt(self, instance_id: str, process: subprocess.Popen[bytes]) -> None:
        """Remember a process this server launched, so the idle timeout can stop it."""
        self._processes[instance_id] = process
        self._last_used[instance_id] = self._clock()

    async def reap_idle(self, idle_seconds: float) -> list[str]:
        """Release instances not used for ``idle_seconds``; returns their ids.

        The cached connection is closed and the instance is forgotten as the default (the
        next call reconnects). A process handed to :meth:`adopt` is also terminated;
        apps that were only attached to, or started by someone else, keep running.
        """
        now = self._clock()
        idle = [i for i, t in self._last_used.items() if now - t >= idle_seconds]

        for instance_id in idle:
            del self._last_used[instance_id]
            client = self._clients.pop(instance_id, None)

            if client is not None:
                await client.close()

            if self._selected == instance_id:
                self._selected = None

            process = self._processes.pop(instance_id, None)

            if process is not None and process.poll() is None:
                process.terminate()
                await asyncio.to_thread(self._reap_process, instance_id, process)

            logger.info("released idle instance '%s'", instance_id)

        return idle

    async def drop(self, instance_id: str) -> None:
        """Close and forget one cached connection after its app exits."""
        client = self._clients.pop(instance_id, None)

        if client is not None:
            await client.close()

        self._last_used.pop(instance_id, None)
        self._processes.pop(instance_id, None)

        if self._selected == instance_id:
            self._selected = None

    @staticmethod
    def _reap_process(instance_id: str, process: subprocess.Popen[bytes]) -> None:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            logger.warning("'%s' ignored terminate(); killing it", instance_id)
            process.kill()
            process.wait()

    async def aclose(self) -> None:
        """Close every cached probe connection."""
        clients, self._clients = list(self._clients.values()), {}

        for client in clients:
            await client.close()

    async def describe_all(self) -> list[InstanceDescription]:
        """Registry data plus a live ``instance_info`` (window titles) from each probe."""
        live = await self.live()

        async def one(info: registry.InstanceInfo) -> InstanceDescription:
            data = info.public()

            try:
                client = await self.client(info.id)
                live_info = as_json_object(
                    await asyncio.wait_for(client.call("instance_info"), timeout=3)
                )
                windows = live_info.get("windows")

                if isinstance(windows, list):
                    data["windows"] = [str(w) for w in windows]

                active = live_info.get("active_window")
                data["active_window"] = active if isinstance(active, str) else None
            except (InstanceError, ProbeConnectionError, TimeoutError, ValueError) as exc:
                data["error"] = str(exc)

            data["selected"] = info.id == self._selected

            return data

        return list(await asyncio.gather(*(one(i) for i in live)))

    async def run_idle_reaper(self, idle_seconds: float, interval: float | None = None) -> None:
        """Release idle instances forever (cancel the task to stop). See :meth:`reap_idle`."""
        pause = interval if interval is not None else max(0.5, min(idle_seconds / 4, 30.0))

        while True:
            await asyncio.sleep(pause)
            await self.reap_idle(idle_seconds)


def _describe(info: registry.InstanceInfo) -> str:
    return f"{info.id} (pid {info.pid}, {info.binding or '?'} {info.qt_version})".strip()
