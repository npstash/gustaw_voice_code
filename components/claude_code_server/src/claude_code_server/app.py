"""Start the Claude server. Exit code 0 stops the launcher, 3 restarts the server."""
from __future__ import annotations

import asyncio
import logging
import ssl
import time
import sys
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from aiohttp import web
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

from voice_code_common import config as cfg
from voice_code_common import gitinfo, logs, tls, vault
from voice_code_common.config import as_str, as_str_list
from voice_code_common.jsontypes import JsonObject, JsonValue

from . import settings
from .api import Api
from .hub import EventHub
from .language import Detect, ReplyLanguage, lingua_detector
from .session import AgentClient, ClaudeSession, claude_env
from .statefile import StateFile

log = logs.get("api")
HELPER = Path(__file__).resolve().parent / "git_credential.py"


class LogForwardHandler(logging.Handler):
    """Send the server log lines to the clients as log events (SRS.md, REQ-091).

    The handler is added with by_level=True: the levels of the server components select the lines.
    At most ``limit`` lines go out in each second. The next line that goes out reports the dropped lines.
    """

    def __init__(self, hub: EventHub, loop: asyncio.AbstractEventLoop, limit: int = 20,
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
        body = (getattr(record, "component", record.name), record.levelname,
                self.formatter.formatTime(record, logs.DATE_FORMAT) if self.formatter else "", message, dropped)
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._publish(*body)
        elif not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._publish, *body)

    def _publish(self, component: str, level: str, when: str, message: str, dropped: int) -> None:
        try:
            if dropped:
                self.hub.log("api", "WARNING", when, f"{dropped} log lines were not sent to the clients (limit)")
            self.hub.log(component, level, when, message)
        except Exception:  # noqa: BLE001 - a log line must never break the server
            pass


class Server:
    def __init__(
        self,
        config: cfg.ConfigFile,
        secrets: vault.Secrets,
        ssl_context: ssl.SSLContext | None,
        *,
        state_dir: Path = settings.STATE_DIR,
        client_factory: Callable[[ClaudeAgentOptions], AgentClient] | None = None,
        detector_factory: Callable[[Iterable[str]], Detect] = lingua_detector,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        git_folder: Path = settings.PROJECT,
        vault_home: Callable[[], Path] | None = None,
    ):
        self.config = config
        self.values = cfg.StartValues(config, settings.applies_at_restart)
        self.secrets = secrets
        self.ssl_context = ssl_context
        self.git_commit = gitinfo.git_commit(git_folder)
        self._vault_home = vault_home if vault_home is not None else self._find_vault_home
        self._detector_factory = detector_factory
        self.hub = EventHub(lambda: config.get_float("server.reply_replay_s"))
        self.language = ReplyLanguage(
            config.get_str("language.default"), lambda: config.get_float("language.threshold"),
            detector_factory(as_str_list("language.supported", config.get("language.supported"))))
        factory: Callable[[ClaudeAgentOptions], AgentClient] = client_factory or ClaudeSDKClient
        self.session = ClaudeSession(
            hub=self.hub, get=self.values.get, state_file=StateFile(state_dir), language=self.language,
            env=self._claude_env, exit_request=self.request_exit, sleep=sleep,
            set_config=lambda key, value: config.set(key, value), client_factory=factory)
        self.api = Api(self, secrets.get("api_user"), secrets.get("api_password"))
        self._exit: asyncio.Future[int] | None = None
        self.port: int | None = None

    def _find_vault_home(self) -> Path:
        return vault.find(self.values.get_str("credentials.vault"), settings.PROJECT)

    def _claude_env(self) -> dict[str, str]:
        return claude_env(self.secrets.get("claude_code_token"), HELPER, sys.executable, self._vault_home())

    def status(self) -> JsonObject:
        current = self.session.current
        return {
            "uptime_s": gitinfo.uptime_s(),
            "git_commit": self.git_commit,
            "session_state": self.session.state,
            "session_id": self.session.session_id,
            "current_command": current.id if current and not current.internal else None,
            "language": self.language.current,
        }

    def applies_at_restart(self, key: str) -> bool:
        return settings.applies_at_restart(key)

    async def set_config(self, key: str, value: JsonValue) -> JsonValue:
        """Save a value. Apply it at once, unless it applies only at restart (DESIGN.md, section 8.5)."""
        value = self.config.set(key, value)
        if key.startswith("logging.levels."):
            logs.set_level(key.rsplit(".", 1)[1], as_str(key, value))
        elif key == "language.supported":
            self.language.set_detector(self._detector_factory(as_str_list(key, value)))
        elif key in ("claude.model", "claude.effort"):
            await self.session.apply_setting(key, value)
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
        site = web.TCPSite(runner, host, port, ssl_context=self.ssl_context)
        tasks: list[asyncio.Task[None]] = []
        try:
            await site.start()
            self.port = runner.addresses[0][1]
            log.info("Listening on %s:%s", host, self.port)
            tasks.append(asyncio.create_task(self.session.silence_check()))
            tasks.append(asyncio.create_task(self.session.heartbeat(
                lambda: f"clients {self.hub.client_count}, free memory {gitinfo.free_memory_mb()} MB")))
            try:
                await self.session.start()
            except Exception as exc:  # noqa: BLE001
                logs.get("claude_session").error("Claude did not start: %s", exc)
            return await self._exit
        finally:
            for task in tasks:
                task.cancel()
            await self.session.shutdown()
            await runner.cleanup()
            logs.remove_handler(forward)


def main() -> int:
    try:
        conf = settings.load()
    except cfg.ConfigError as exc:
        logs.setup({}, settings.LOG_FILE, settings.COMPONENTS)
        logs.get("api").error("Configuration: %s", exc)
        return 1
    logs.setup(conf.get_str_map("logging.levels"), settings.LOG_FILE, settings.COMPONENTS)
    log.info("Claude server starts, version %s", gitinfo.version(settings.PROJECT))
    try:
        secrets = vault.from_config(settings.PROJECT, conf.section("credentials")).open()
        context = tls.server_context(settings.resolve(conf.get_str("listen.cert_file")),
                                     secrets.get("tls_private_key"), settings.TLS_SCRATCH)
    except (vault.SecretError, OSError, ssl.SSLError) as exc:
        log.error("Start failed: %s", exc)
        return 1
    server = Server(conf, secrets, context)
    try:
        code = asyncio.run(server.run())
    except KeyboardInterrupt:
        code = 0
    except Exception:  # noqa: BLE001 - write the cause to the log, then let the launcher restart
        log.exception("The server stopped with an error")
        code = 1
    log.info("Claude server ends with exit code %s", code)
    return code
