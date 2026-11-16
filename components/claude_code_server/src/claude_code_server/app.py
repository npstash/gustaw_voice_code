"""Start the Claude server. Exit code 0 stops the launcher. Another code restarts it after 10 seconds.

The server has no route that restarts it. The Agent Broker restarts the container.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from aiohttp import web
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

from voice_code_common import config as cfg
from voice_code_common import gitinfo, logs, messages, vault
from voice_code_common.config import as_str, as_str_list
from voice_code_common.jsontypes import JsonValue

from . import settings
from .api import Api
from .catalogue import Catalogue, ChatStore, ChatStoreError, SdkChatStore
from .hub import AgentEvents, EventHub
from .language import Detect, lingua_detector
from .session import AgentClient, Sessions, claude_env

log = logs.get("api")
HELPER = Path(__file__).resolve().parent / "git_credential.py"
SHUTDOWN_FLUSH_S = 0.2      # the time that the agent streams get to write the stop notice


def _level(number: int) -> str:
    """The level name of the schema. CRITICAL gives ERROR."""
    if number >= logging.ERROR:
        return "ERROR"
    if number >= logging.WARNING:
        return "WARNING"
    return "INFO" if number >= logging.INFO else "DEBUG"


class LogForwardHandler(logging.Handler):
    """Send the server log lines to the agent stream as log events (SRS.md, REQ-091).

    The handler is added with by_level=True: the levels of the server components select the lines.
    At most ``limit`` lines go out in each second. The next line that goes out reports the dropped lines.
    ``logging`` holds the lock of the handler during ``emit``. A line of another thread goes to the loop.
    """

    def __init__(self, hub: AgentEvents, loop: asyncio.AbstractEventLoop, limit: int = 20,
                 clock: Callable[[], float] = time.monotonic):
        super().__init__(logging.DEBUG)
        self.hub = hub
        self.loop = loop
        self.limit = limit
        self.clock = clock
        self._second = -1
        self._sent = 0
        self.dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        now = int(self.clock())
        if now != self._second:
            self._second, self._sent = now, 0
        if self._sent >= self.limit:
            self.dropped += 1
            return
        self._sent += 1
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            message = str(record.msg)
        if record.exc_info and record.exc_info[1] is not None:
            message += f" ({type(record.exc_info[1]).__name__}: {record.exc_info[1]})"
        dropped, self.dropped = self.dropped, 0
        body = (str(getattr(record, "component", record.name)), _level(record.levelno),
                self.formatter.formatTime(record, logs.DATE_FORMAT) if self.formatter else "", message, dropped)
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._publish(*body)
        elif not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self._publish, *body)
            except RuntimeError:
                pass    # the loop closed after the check; a log line must never break the caller

    def _publish(self, component: str, level: str, when: str, message: str, dropped: int) -> None:
        try:
            if dropped:
                self.hub.log("api", "WARNING", when, f"{dropped} log lines were not sent to the clients (limit)")
            self.hub.log(component, level, when, message)
        except Exception:  # noqa: BLE001 - a log line must never break the server
            pass


class Server:
    """The Claude server. It implements ``api.ServerPort``.

    ``store`` is the session store of Claude Code. The other parameters are for tests.
    """

    def __init__(
        self,
        config: cfg.ConfigFile,
        secrets: vault.Secrets,
        store: ChatStore,
        *,
        client_factory: Callable[[ClaudeAgentOptions], AgentClient] | None = None,
        detector_factory: Callable[[Iterable[str]], Detect] = lingua_detector,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        git_folder: Path = settings.PROJECT,
        vault_home: Callable[[], Path] | None = None,
    ):
        self.config = config
        self.values = cfg.StartValues(config, settings.applies_at_restart)
        self.secrets = secrets
        self.version = gitinfo.version(git_folder)
        self._vault_home = vault_home if vault_home is not None else self._find_vault_home
        self._detector_factory = detector_factory
        self._tasks: set[asyncio.Task[None]] = set()
        self.hub = EventHub(lambda: config.get_float("server.reply_replay_s"))
        # The catalogue logs an ERROR if WORKSPACE_ROOT is not usable (decision B4).
        self.catalogue = Catalogue(store, self.values.get_str("server.workspace_root"))
        factory: Callable[[ClaudeAgentOptions], AgentClient] = client_factory or ClaudeSDKClient
        self.sessions = Sessions(
            hub=self.hub, catalogue=self.catalogue, get=self.values.get, env=self._claude_env,
            detect=detector_factory(as_str_list("language.supported", config.get("language.supported"))),
            set_config=self.keep_config, client_factory=factory, sleep=sleep)
        self.api = Api(self)
        self._exit: asyncio.Future[int] | None = None
        self.port: int | None = None

    def _find_vault_home(self) -> Path:
        return vault.find(self.values.get_str("credentials.vault"), settings.PROJECT)

    def _claude_env(self) -> dict[str, str]:
        return claude_env(self.secrets.get("claude_code_token"), HELPER, sys.executable, self._vault_home())

    def uptime_s(self) -> int:
        return gitinfo.uptime_s()

    def applies_at_restart(self, key: str) -> bool:
        return settings.applies_at_restart(key)

    def _store(self, key: str, value: JsonValue) -> JsonValue:
        """Save a value. Apply the parts that need no ``await`` (DESIGN.md, section 8.5)."""
        value = self.config.set(key, value)
        if key.startswith("logging.levels."):
            logs.set_level(key.rsplit(".", 1)[1], as_str(key, value))
        elif key == "language.supported":
            self.sessions.set_detector(self._detector_factory(as_str_list(key, value)))
        return value

    async def set_config(self, key: str, value: JsonValue) -> JsonValue:
        """Save a value from ``PUT /config/{key}``. A model or an effort goes to each open session."""
        value = self._store(key, value)
        await self.sessions.apply_setting(key, value)
        return value

    def keep_config(self, key: str, value: JsonValue, origin: str) -> JsonValue:
        """Save a value that the session ``origin`` got from a slash command. The same path as ``set_config``.

        The session ``origin`` has the value already: the open sessions get it, but not this one.

        The callback has no ``await``: the task that applies the value to the open sessions
        runs in the background.
        """
        value = self._store(key, value)
        if key in ("claude.model", "claude.effort"):
            task = asyncio.get_running_loop().create_task(self.sessions.apply_setting(key, value, origin))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return value

    def request_exit(self, code: int) -> None:
        if self._exit is not None and not self._exit.done():
            self._exit.set_result(code)

    async def run(self, host: str | None = None, port: int | None = None) -> int:
        loop = asyncio.get_running_loop()
        self._exit = loop.create_future()
        forward = LogForwardHandler(self.hub, loop)
        logs.add_handler(forward, by_level=True)
        runner = web.AppRunner(self.api.app(), handle_signals=False, shutdown_timeout=2)
        await runner.setup()
        host = host if host is not None else self.values.get_str("listen.host")
        port = port if port is not None else self.values.get_int("listen.port")
        site = web.TCPSite(runner, host, port)
        tasks: list[asyncio.Task[None]] = []
        try:
            await site.start()
            self.port = runner.addresses[0][1]
            log.info("Listening on %s:%s", host, self.port)
            if self.catalogue.root_error is not None:
                # The line of the catalogue came before the log handler. This line goes to the agent stream.
                log.error("POST /sessions answers 404 workspace_not_found: %s", self.catalogue.root_error)
            tasks.append(asyncio.create_task(self.sessions.silence_check()))
            tasks.append(asyncio.create_task(self.sessions.heartbeat(
                lambda: f"free memory {gitinfo.free_memory_mb()} MB")))
            return await self._exit
        finally:
            self.hub.agent_notice("lifecycle", "Claude server stops.")
            await asyncio.sleep(SHUTDOWN_FLUSH_S)
            self.hub.close_agent_streams()
            # End the session streams too. Else the cleanup of the runner waits for them and then breaks them.
            self.api.close_streams()
            for task in [*tasks, *self._tasks]:
                task.cancel()
            await self.sessions.shutdown()
            await runner.cleanup()
            logs.remove_handler(forward)


async def serve(server: Server) -> int:
    """Run the server until SIGTERM or SIGINT. Both give exit code 0 (a stop of the container)."""
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, server.request_exit, 0)
    return await server.run()


def main() -> int:
    try:
        conf = settings.load()
    except cfg.ConfigError as exc:
        logs.setup({}, settings.LOG_FILE, settings.COMPONENTS)
        logs.get("api").error("Configuration: %s", exc)
        return 1
    logs.setup(conf.get_str_map("logging.levels"), settings.LOG_FILE, settings.COMPONENTS)
    messages.set_start(settings.PROJECT)
    log.info("Claude server starts, version %s", gitinfo.version(settings.PROJECT))
    try:
        secrets = vault.from_config(settings.PROJECT, conf.section("credentials")).open()
        # HOME is the home folder of Claude Code (compose.yaml: .local_assets/home/ of this component).
        store = SdkChatStore(Path.home())
    except (vault.SecretError, OSError, ChatStoreError) as exc:
        log.error("Start failed: %s", exc)
        return 1
    server = Server(conf, secrets, store)
    try:
        code = asyncio.run(serve(server))
    except KeyboardInterrupt:
        code = 0
    except Exception:  # noqa: BLE001 - write the cause to the log, then let the launcher restart
        log.exception("The server stopped with an error")
        code = 1
    log.info("Claude server ends with exit code %s", code)
    return code
