r"""Server configuration: a TOML file, environment variables and command-line flags.

Precedence, highest first: **CLI flag > environment variable > config file > default**.
Every option has one CLI flag, one environment variable and one config-file key; the
table in :data:`OPTIONS` is the single schema (the README is generated from the same
names). Unknown keys in the config file are an error, so a typo cannot silently do nothing.

Config file (``qtpy-mcp.toml``, chosen with ``--config`` / ``QTPY_MCP_CONFIG``)::

    capabilities = ["core", "input"]  # same syntax as --capabilities (string or list)
    read_only = false
    os_input = "minimal"            # "minimal", "on" or "off": real OS mouse/keyboard input
    instance = "houdini"            # default target when several apps run
    output_dir = "out"              # relative paths are relative to this file
    file_paths = "relative"         # or "absolute"
    redact = ['token=\\w+']         # regexes scrubbed from text returned to the model
    secrets = ".env"                # dotenv file for ${secret:NAME} placeholders
    transport = "stdio"             # or "http"
    idle_timeout = 900              # seconds

    [timeouts]                      # all in seconds
    action = 30
    wait = 5
    screenshot = 30

    [screenshot]
    max_width = 1920
    max_height = 1080

    [http]
    host = "127.0.0.1"
    port = 8000
    allowed_hosts = ["qt.example.test"]
"""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, TypeVar

from qtpy_mcp.server import capabilities
from qtpy_mcp.server import os_input as os_policy

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on Python 3.10 only
    import tomli as tomllib

logger = logging.getLogger("qtpy_mcp.server.config")

ENV_CONFIG = "QTPY_MCP_CONFIG"
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_DEFAULT_ACTION_TIMEOUT_S = 30.0
_DEFAULT_WAIT_TIMEOUT_S = 5.0
_DEFAULT_SCREENSHOT_TIMEOUT_S = 30.0
_DEFAULT_MAX_WIDTH = 1920
_DEFAULT_MAX_HEIGHT = 1080
_DEFAULT_HTTP_PORT = 8000
_REDACTED = "[redacted]"

FilePaths = Literal["relative", "absolute"]
Transport = Literal["stdio", "http"]

_T = TypeVar("_T")
_PLACEHOLDER = re.compile(r"\$\{secret:([A-Za-z_][A-Za-z0-9_]*)\}")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ConfigError(ValueError):
    """A bad option value or an unreadable config / secrets file."""


@dataclass(frozen=True)
class Option:
    """One configurable setting: where each layer finds it."""

    key: str
    env: str
    file: tuple[str, ...]
    help: str

    @property
    def flag(self) -> str:
        """Return the command-line flag of this option."""
        return "--" + self.key.replace("_", "-")


#: The schema. ``key`` is also the argparse ``dest``.
# Uses, or must run after, a definition above it, so it cannot move up.
OPTIONS: tuple[Option, ...] = (  # colint: ignore[STY-004]
    Option(
        "capabilities", "QTPY_MCP_CAPABILITIES", ("capabilities",), "capability groups (see below)"
    ),
    Option("read_only", "QTPY_MCP_READ_ONLY", ("read_only",), "expose only tools that never write"),
    Option(
        "os_input",
        "QTPY_MCP_OS_INPUT",
        ("os_input",),
        "real OS mouse/keyboard input: 'minimal' (default: only qt_drag and qt_keys), "
        "'on' (every input tool) or 'off' (hidden from the model)",
    ),
    Option(
        "instance",
        "QTPY_MCP_INSTANCE",
        ("instance",),
        "default target app (id, pid, name or window words) when several run",
    ),
    Option(
        "action_timeout",
        "QTPY_MCP_ACTION_TIMEOUT",
        ("timeouts", "action"),
        "seconds to wait for the app to answer one request "
        f"(default {_DEFAULT_ACTION_TIMEOUT_S:g})",
    ),
    Option(
        "wait_timeout",
        "QTPY_MCP_WAIT_TIMEOUT",
        ("timeouts", "wait"),
        f"default seconds for qt_wait_for (default {_DEFAULT_WAIT_TIMEOUT_S:g})",
    ),
    Option(
        "screenshot_timeout",
        "QTPY_MCP_SCREENSHOT_TIMEOUT",
        ("timeouts", "screenshot"),
        f"seconds to wait for a screenshot (default {_DEFAULT_SCREENSHOT_TIMEOUT_S:g})",
    ),
    Option(
        "output_dir",
        "QTPY_MCP_OUTPUT_DIR",
        ("output_dir",),
        "save screenshots, GIFs and diffs here; tools report paths relative to it",
    ),
    Option(
        "file_paths",
        "QTPY_MCP_FILE_PATHS",
        ("file_paths",),
        "'relative' (to --output-dir, default) or 'absolute' paths in tool results",
    ),
    Option(
        "screenshot_max_width",
        "QTPY_MCP_SCREENSHOT_MAX_WIDTH",
        ("screenshot", "max_width"),
        f"largest screenshot width in pixels (default {_DEFAULT_MAX_WIDTH})",
    ),
    Option(
        "screenshot_max_height",
        "QTPY_MCP_SCREENSHOT_MAX_HEIGHT",
        ("screenshot", "max_height"),
        f"largest screenshot height in pixels (default {_DEFAULT_MAX_HEIGHT})",
    ),
    Option(
        "redact",
        "QTPY_MCP_REDACT",
        ("redact",),
        "regex scrubbed from text returned to the model (repeatable; env: one per line)",
    ),
    Option(
        "secrets",
        "QTPY_MCP_SECRETS",
        ("secrets",),
        "dotenv file; use ${secret:NAME} in qt_type, values are never echoed back",
    ),
    Option(
        "transport",
        "QTPY_MCP_TRANSPORT",
        ("transport",),
        "'stdio' (default) or 'http' (streamable HTTP; implied by --port)",
    ),
    Option(
        "host",
        "QTPY_MCP_HTTP_HOST",
        ("http", "host"),
        "HTTP bind address (default 127.0.0.1; anything else is unauthenticated exposure)",
    ),
    Option(
        "port",
        "QTPY_MCP_HTTP_PORT",
        ("http", "port"),
        f"HTTP port; implies the http transport (default {_DEFAULT_HTTP_PORT})",
    ),
    Option(
        "allowed_hosts",
        "QTPY_MCP_ALLOWED_HOSTS",
        ("http", "allowed_hosts"),
        "extra Host header values the HTTP server accepts (comma-separated)",
    ),
    Option(
        "idle_timeout",
        "QTPY_MCP_IDLE_TIMEOUT",
        ("idle_timeout",),
        "seconds without use before an instance is released (0 = never, default)",
    ),
)
# Uses, or must run after, a definition above it, so it cannot move up.
_BY_KEY: Mapping[str, Option] = {o.key: o for o in OPTIONS}  # colint: ignore[STY-004]


@dataclass(frozen=True)
class Settings:
    """The resolved configuration."""

    capabilities: capabilities.CapabilitiesConfig = field(
        default_factory=capabilities.CapabilitiesConfig
    )
    os_input: os_policy.OsInput = os_policy.DEFAULT_OS_INPUT
    instance: str | None = None
    action_timeout: float = _DEFAULT_ACTION_TIMEOUT_S
    wait_timeout: float = _DEFAULT_WAIT_TIMEOUT_S
    screenshot_timeout: float = _DEFAULT_SCREENSHOT_TIMEOUT_S
    output_dir: Path | None = None
    file_paths: FilePaths = "relative"
    screenshot_max_width: int = _DEFAULT_MAX_WIDTH
    screenshot_max_height: int = _DEFAULT_MAX_HEIGHT
    redact: tuple[re.Pattern[str], ...] = ()
    secrets: Mapping[str, str] = field(default_factory=dict)
    transport: Transport = "stdio"
    host: str = "127.0.0.1"
    port: int = _DEFAULT_HTTP_PORT
    allowed_hosts: tuple[str, ...] = ()
    idle_timeout: float = 0.0

    @property
    def wait_timeout_ms(self) -> int:
        """Return the wait timeout in milliseconds."""
        return round(self.wait_timeout * 1000)

    # ---- secrets and redaction

    def expand_secrets(self, text: str) -> str:
        """Replace ``${secret:NAME}`` with the secret's value."""

        # Looking the value up is part of this helper's job.
        def sub(match: re.Match[str]) -> str:  # colint: ignore[API-002]
            name = match.group(1)

            if name not in self.secrets:
                known = ", ".join(sorted(self.secrets)) or "none loaded (start with --secrets)"

                raise ConfigError(f"unknown secret {name!r}; available: {known}")

            return self.secrets[name]

        return _PLACEHOLDER.sub(sub, text)

    def scrub(self, text: str) -> str:
        """Hide secret values (as their placeholder) and redaction-rule matches."""
        for name, value in sorted(self.secrets.items(), key=lambda kv: -len(kv[1])):
            if value:
                text = text.replace(value, f"${{secret:{name}}}")

        for pattern in self.redact:
            text = pattern.sub(_REDACTED, text)

        return text

    # ---- file paths

    def display_path(self, path: str | Path) -> str:
        """A path as tools should report it (``--file-paths``)."""
        target = Path(path)

        if self.file_paths == "relative" and self.output_dir is not None:
            try:
                return target.resolve().relative_to(self.output_dir.resolve()).as_posix()
            except ValueError:
                logger.debug("'%s' is outside the output dir; reporting it unchanged", target)

        return str(target)

    # ---- HTTP

    @property
    def beyond_loopback(self) -> bool:
        """Return whether the host is reachable from other machines."""
        return self.host not in _LOOPBACK_HOSTS


# ------------------------------------------------------------------ active settings

# Uses, or must run after, a definition above it, so it cannot move up.
_current = Settings()  # colint: ignore[STY-004]


# ------------------------------------------------------------------ parsing


def _as_str(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"expected a non-empty string, got {raw!r}")

    return raw.strip()


def _as_bool(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw

    if isinstance(raw, str) and raw.strip().lower() in {"1", "true", "yes", "on"}:
        return True

    if isinstance(raw, str) and raw.strip().lower() in {"0", "false", "no", "off", ""}:
        return False

    raise ConfigError(f"expected true or false, got {raw!r}")


def _as_float(raw: object, *, allow_zero: bool = False) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ConfigError(f"expected a number, got {raw!r}")

    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"expected a number, got {raw!r}") from exc

    if value < 0 or (value == 0 and not allow_zero):
        raise ConfigError(
            f"must be {'zero or ' if allow_zero else ''}greater than zero, got {raw!r}"
        )

    return value


def _as_int(raw: object, *, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise ConfigError(f"expected a whole number, got {raw!r}")

    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"expected a whole number, got {raw!r}") from exc

    if not low <= value <= high:
        raise ConfigError(f"must be between {low} and {high}, got {value}")

    return value


def _as_list(raw: object, *, sep: str) -> list[str]:
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(sep) if part.strip()]

    if isinstance(raw, Sequence) and all(isinstance(item, str) for item in raw):
        return [str(item).strip() for item in raw if str(item).strip()]

    raise ConfigError(f"expected a list of strings, got {raw!r}")


def _as_choice(raw: object, choices: Sequence[str]) -> str:
    value = _as_str(raw).lower()

    if value not in choices:
        raise ConfigError(f"must be one of {', '.join(choices)}; got {raw!r}")

    return value


def _os_input_value(choice: str) -> os_policy.OsInput:
    if choice == "off":
        return "off"

    return "minimal" if choice == "minimal" else "on"


def _as_patterns(raw: object) -> tuple[re.Pattern[str], ...]:
    patterns = []

    for text in _as_list(raw, sep="\n"):
        try:
            patterns.append(re.compile(text))
        except re.error as exc:
            raise ConfigError(f"invalid regular expression {text!r}: {exc}") from exc

    return tuple(patterns)


def _parse_dotenv(text: str) -> dict[str, str]:
    """Parse ``NAME=value`` lines (``export`` prefix, quotes and ``#`` comments allowed)."""
    values: dict[str, str] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()

        if not stripped or stripped.startswith("#"):
            continue

        stripped = stripped.removeprefix("export ").lstrip()
        name, sep, value = stripped.partition("=")
        name = name.strip()

        if not sep or not _NAME.fullmatch(name):
            raise ConfigError(f"secrets file line {number}: expected NAME=value")

        value = value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]

        values[name] = value

    return values


def _load_secrets(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read secrets file {path}: {exc}") from exc

    if os.name == "posix" and path.stat().st_mode & 0o077:
        logger.warning(
            "secrets file '%s' is readable by other users; run: chmod 600 '%s'", path, path
        )

    return _parse_dotenv(text)


def _nested(table: Mapping[str, object], path: tuple[str, ...]) -> object | None:
    node: object = table

    for part in path:
        if not isinstance(node, Mapping) or part not in node:
            return None

        node = node[part]

    return node


def _known_file_paths() -> set[tuple[str, ...]]:
    return {o.file for o in OPTIONS}


def _check_file_keys(table: Mapping[str, object], prefix: tuple[str, ...] = ()) -> None:
    known = _known_file_paths()

    for key, value in table.items():
        here = (*prefix, key)

        if here in known:
            continue

        if isinstance(value, Mapping) and any(k[: len(here)] == here for k in known):
            _check_file_keys(value, here)

            continue

        raise ConfigError(f"unknown key {'.'.join(here)!r} in config file")


def _read_toml(path: Path) -> Mapping[str, object]:
    """Read a TOML file, reporting failures as ``ConfigError``."""
    try:
        with path.open("rb") as handle:
            table: Mapping[str, object] = tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc

    try:
        _check_file_keys(table)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    return table


def _option_values(path: Path, table: Mapping[str, object]) -> dict[str, object]:
    """Collect the configured options, resolving relative paths."""
    values: dict[str, object] = {}

    for option in OPTIONS:
        raw = _nested(table, option.file)

        if raw is None:
            continue

        if option.key in {"output_dir", "secrets"} and isinstance(raw, str):
            raw = str((path.parent / raw).resolve())

        values[option.key] = raw

    return values


def _load_file(path: Path) -> dict[str, object]:
    """Read a config file into ``{option key: raw value}``; relative paths resolve to it."""
    table = _read_toml(path)

    return _option_values(path, table)


def _env_values(env: Mapping[str, str]) -> dict[str, object]:
    return {o.key: env[o.env] for o in OPTIONS if o.env in env}


def resolve(
    cli: Mapping[str, object] | None = None,
    env: Mapping[str, str] | None = None,
    config_path: str | Path | None = None,
) -> Settings:
    """Merge the layers (CLI > env > file > default) into :class:`Settings`.

    ``cli`` maps option keys to the raw flag values (``None`` or missing = not given).
    ``config_path`` overrides ``QTPY_MCP_CONFIG``.
    """
    source = os.environ if env is None else env
    cli_values = {k: v for k, v in (cli or {}).items() if v is not None and k in _BY_KEY}
    file_path = config_path or source.get(ENV_CONFIG)
    file_values = _load_file(Path(file_path)) if file_path else {}
    layers: list[tuple[Callable[[Option], str], Mapping[str, object]]] = [
        (lambda o: o.flag, cli_values),
        (lambda o: o.env, _env_values(source)),
        (lambda o: f"config file [{'.'.join(o.file)}]", file_values),
    ]

    def pick(key: str, parse: Callable[[object], _T], default: _T) -> _T:
        option = _BY_KEY[key]

        for label, values in layers:
            raw = values.get(key)

            if raw is None:
                continue

            try:
                return parse(raw)
            except ConfigError as exc:
                raise ConfigError(f"{label(option)}: {exc}") from exc

        return default

    def parse_capabilities_option(raw: object) -> capabilities.CapabilitiesConfig:
        try:
            return capabilities.CapabilitiesConfig(
                groups=capabilities.parse_capabilities(",".join(_as_list(raw, sep=",")))
            )
        except capabilities.CapabilitiesError as exc:
            raise ConfigError(str(exc)) from exc

    groups = pick("capabilities", parse_capabilities_option, capabilities.CapabilitiesConfig())
    read_only = pick("read_only", _as_bool, default=False)
    os_input_choice = pick(
        "os_input",
        lambda r: _os_input_value(_as_choice(r, os_policy.OS_INPUT_CHOICES)),
        os_policy.DEFAULT_OS_INPUT,
    )
    port_set = any(values.get("port") is not None for _, values in layers)
    transport = pick("transport", lambda r: _as_choice(r, ("stdio", "http")), "")

    if not transport:
        transport = "http" if port_set else "stdio"

    if transport == "stdio" and port_set:
        raise ConfigError("a port was given but the transport is 'stdio'; use --transport http")

    secrets_path = pick("secrets", lambda r: Path(_as_str(r)), None)
    file_paths = pick("file_paths", lambda r: _as_choice(r, ("relative", "absolute")), "relative")
    output_dir = pick("output_dir", lambda r: Path(_as_str(r)).expanduser().resolve(), None)

    return Settings(
        capabilities=replace(groups, read_only=read_only),
        os_input=os_input_choice,
        instance=pick("instance", _as_str, None),
        action_timeout=pick("action_timeout", _as_float, _DEFAULT_ACTION_TIMEOUT_S),
        wait_timeout=pick("wait_timeout", _as_float, _DEFAULT_WAIT_TIMEOUT_S),
        screenshot_timeout=pick("screenshot_timeout", _as_float, _DEFAULT_SCREENSHOT_TIMEOUT_S),
        output_dir=output_dir,
        file_paths="absolute" if file_paths == "absolute" else "relative",
        screenshot_max_width=pick(
            "screenshot_max_width", lambda r: _as_int(r, low=1, high=7680), _DEFAULT_MAX_WIDTH
        ),
        screenshot_max_height=pick(
            "screenshot_max_height", lambda r: _as_int(r, low=1, high=4320), _DEFAULT_MAX_HEIGHT
        ),
        redact=pick("redact", _as_patterns, ()),
        secrets=_load_secrets(secrets_path) if secrets_path else {},
        transport="http" if transport == "http" else "stdio",
        host=pick("host", _as_str, "127.0.0.1"),
        port=pick("port", lambda r: _as_int(r, low=1, high=65535), _DEFAULT_HTTP_PORT),
        allowed_hosts=tuple(pick("allowed_hosts", lambda r: _as_list(r, sep=","), [])),
        idle_timeout=pick("idle_timeout", lambda r: _as_float(r, allow_zero=True), 0.0),
    )


def current() -> Settings:
    """Return the settings in effect."""
    return _current


def apply(settings: Settings) -> None:
    """Make ``settings`` the active configuration (also applies the capability groups)."""
    global _current
    _current = settings
    capabilities.apply(settings.capabilities)
    os_policy.set_policy(settings.os_input)

    if settings.output_dir is not None:
        os.environ["QTPY_MCP_EVIDENCE_DIR"] = str(settings.output_dir)


def http_warning(settings: Settings) -> str | None:
    """The warning to show when the HTTP server listens beyond this machine."""
    # Safe to call in any state is this function's contract.
    if settings.transport != "http" or not settings.beyond_loopback:  # colint: ignore[API-001]
        return None

    return (
        f"WARNING: qtpy-mcp is listening on {settings.host}:{settings.port}, not only on "
        "this machine, and the HTTP transport has NO authentication. Anyone who can reach "
        "this port can click, type and read screens in every Qt app it controls. Bind to "
        "127.0.0.1 unless the network is trusted, and set --allowed-hosts."
    )
