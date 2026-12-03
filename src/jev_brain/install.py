"""Plan agent-config edits, then write them only when asked.

`plan_install` decides the paths and the file bytes. `apply_install` either prints
that plan or writes those files. Nothing is written unless `yes` is true.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import stat
import sysconfig
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

AGENTS = ("claude-code", "cursor", "codex")


def server_command() -> str:
    """Absolute path of the installed server, so a GUI client's short PATH still finds it."""
    name = "jev-brain-mcp" + (".exe" if os.name == "nt" else "")
    installed = Path(sysconfig.get_path("scripts")) / name
    if installed.is_file() and os.access(installed, os.X_OK):
        return str(installed.absolute())
    found = shutil.which("jev-brain-mcp")
    return str(Path(found).absolute()) if found else "jev-brain-mcp"


def _server_entry() -> dict:
    return {"type": "stdio", "command": server_command(), "args": []}


def _toml_block() -> str:
    # TOML accepts Unicode scalars directly, but forbids a literal DEL.
    command = json.dumps(server_command(), ensure_ascii=False).replace("\x7f", r"\u007f")
    return f"[mcp_servers.jev-brain]\ncommand = {command}\nargs = []\n"


class InstallError(ValueError):
    """The home or an existing config cannot be updated safely."""


@dataclass(frozen=True)
class PlannedWrite:
    """One file under home, and the exact bytes that would replace it."""

    path: Path
    content: str
    existing: str | None = None


def plan_install(home: Path, agents: tuple[str, ...] | list[str] = AGENTS) -> list[PlannedWrite]:
    """Return the files install would write. Does not create or modify anything."""
    root = _home_dir(home)
    chosen = _agents(agents)
    planned: list[PlannedWrite] = []
    for name in chosen:
        path = _config_path(root, name)
        try:
            existing = _read(path)
            content = _upsert_toml(existing or "") if name == "codex" else _upsert_json(existing)
        except (InstallError, OSError, UnicodeError) as exc:
            raise InstallError(f"Review {path} for manual setup. {exc}") from exc
        if content != existing:
            # Check every selected destination while the install is still read-only.
            parent = path.parent if path.parent.exists() else root
            temporary = path.with_name(path.name + ".jev-brain-tmp")
            if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
                raise InstallError(f"Directory unavailable for writing. Set up {path} manually.")
            if temporary.exists() or temporary.is_symlink():
                raise InstallError(f"refusing to replace {temporary}. Set up {path} manually.")
            _check_project_scopes(root, name, path, existing)
        planned.append(PlannedWrite(path, content, existing))
    return planned


def apply_install(home: Path, planned: list[PlannedWrite], *, yes: bool) -> str:
    """Print the plan. Write the files only when `yes` is true."""
    root = _home_dir(home)
    lines = [f"home: {root}"]
    for item in planned:
        _require_inside(root, item.path)
        lines.append(f"agent: {_AGENT_LABELS.get(item.path.name, item.path.name)}")
        lines.append(f"file: {item.path.relative_to(root).as_posix()}")
        lines.append("keep existing MCP configuration" if item.content == item.existing else
                     f"add jev-brain with command {server_command()}")
    if not yes:
        lines.append("dry run: no files written. Pass --yes to write them.")
        return "\n".join(lines) + "\n"
    for item in planned:
        if item.content != item.existing:
            if _read(item.path) != item.existing:
                raise InstallError("Agent configuration changed during installation. Run install again.")
            _write(root, item)
    lines.append("wrote the files above.")
    return "\n".join(lines) + "\n"


def _agents(agents: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    if not agents:
        raise InstallError("at least one agent is required")
    unknown = [name for name in agents if name not in AGENTS]
    if unknown:
        raise InstallError(f"unknown agent {unknown[0]!r}")
    seen: list[str] = []
    for name in agents:
        if name not in seen:
            seen.append(name)
    return tuple(seen)


def _home_dir(home: Path) -> Path:
    root = Path(home).expanduser().resolve()
    if not root.is_dir():
        raise InstallError(f"home is not a directory: {root}")
    return root


_AGENT_LABELS = {
    ".claude.json": "Claude Code",
    "mcp.json": "Cursor",
    "config.toml": "Codex",
}


def _config_path(home: Path, agent: str) -> Path:
    if agent == "claude-code":
        selected = os.environ.get("CLAUDE_CONFIG_DIR")
        if not selected:
            return _require_inside(home, home / ".claude.json")
        profile, filename = Path(selected), ".claude.json"
    elif agent == "cursor":
        return _require_inside(home, home / ".cursor" / "mcp.json")
    elif agent == "codex":
        selected = os.environ.get("CODEX_HOME")
        profile = Path(selected) if selected else home / ".codex"
        filename = "config.toml"
    else:
        raise InstallError(f"unknown agent {agent!r}")

    path = profile.absolute() / filename
    try:
        if (selected or profile.exists() or profile.is_symlink()) and not profile.is_dir():
            raise InstallError("The profile must be an existing directory.")
        if path.is_symlink():
            raise InstallError("The config file is a symbolic link.")
        return _require_inside(home, path)
    except (InstallError, OSError, RuntimeError) as exc:
        raise InstallError(f"{_AGENT_LABELS[filename]} requires manual setup at {path}. {exc}") from exc


def _require_inside(home: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(home):
        raise InstallError(f"refusing to write outside home: {resolved}")
    return resolved


def _read(path: Path) -> str | None:
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise InstallError(f"refusing to replace {path}")
    return path.read_text(encoding="utf-8")


def _write(home: Path, item: PlannedWrite) -> None:
    path = _require_inside(home, item.path)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise InstallError(f"refusing to replace {path}")
    parent = path.parent
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise InstallError(f"refusing to replace {parent}")
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink() or not parent.is_dir():
        raise InstallError(f"refusing to replace {parent}")
    _require_inside(home, parent)
    temporary = path.with_name(path.name + ".jev-brain-tmp")
    # Do not resolve this path: resolve() would follow a symlink out of home.
    _refuse_before_write(temporary)
    fd = _open_exclusive(temporary)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InstallError(f"refusing to replace {temporary}")
        _write_all(fd, item.content.encode("utf-8"))
    except Exception:
        os.close(fd)
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    os.close(fd)
    os.replace(temporary, path)


def _refuse_before_write(path: Path) -> None:
    """Refuse a symlink or a non-regular file before any byte is written."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise InstallError(f"refusing to replace {path}")


def _open_exclusive(path: Path) -> int:
    """Create a new regular file. O_EXCL fails on any existing name, a symlink included, and O_NOFOLLOW adds the
    same where the OS has it (Windows does not)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        return os.open(path, flags, 0o600)
    except OSError as exc:
        raise InstallError(f"refusing to replace {path}") from exc


def _write_all(fd: int, payload: bytes) -> None:
    view = memoryview(payload)
    while view:
        wrote = os.write(fd, view)
        if wrote <= 0:
            raise InstallError("could not write agent config")
        view = view[wrote:]


def _unique_keys(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise InstallError("Agent config contains duplicate JSON keys.")
        values[key] = value
    return values


def _json_object(text: str) -> dict:
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except json.JSONDecodeError as exc:
        raise InstallError(f"agent config is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InstallError("agent config must be a JSON object")
    return data


def _project_configs(home: Path, agent: str, user_config: Path, existing: str | None):
    cwd = Path.cwd()
    ancestors = (cwd, *cwd.parents)
    if agent == "codex":
        # The user TOML has already passed _upsert_toml. A project layer
        # cannot choose its own root or exclude a parent from inspection.
        markers = tomllib.loads(existing or "").get("project_root_markers", [".git"])
        if not isinstance(markers, list) or not all(isinstance(m, str) and m for m in markers):
            raise InstallError(f"Review project_root_markers in {user_config} before installing.")
        root = next((p for p in ancestors if any((p / marker).exists() for marker in markers)), cwd)
        for directory in ancestors:
            layer = directory / ".codex/config.toml"
            if layer != user_config:
                yield layer
            if directory == root:
                break
        return

    if agent == "claude-code":
        profile = user_config.parent if os.environ.get("CLAUDE_CONFIG_DIR") else home / ".claude"
        yield profile / "settings.json"
    for directory in ancestors:
        # On Windows the working directory can retain an 8.3 alias for home.
        try:
            at_home = directory.samefile(home)
        except OSError as exc:
            raise InstallError(
                f"Review {directory} before installing. Cannot identify the home boundary. {exc}"
            ) from exc
        if at_home and directory != cwd:
            break
        if agent == "cursor":
            if not at_home:
                yield directory / ".cursor/mcp.json"
        else:
            yield directory / ".mcp.json"
            yield directory / ".claude/settings.json"
            yield directory / ".claude/settings.local.json"
        if at_home or (directory / ".git").exists():
            break


def _check_project_scopes(home: Path, agent: str, user_config: Path, existing: str | None) -> None:
    for path in dict.fromkeys(_project_configs(home, agent, user_config, existing)):
        try:
            if path.is_symlink():
                raise InstallError("Review this linked configuration before installing.")
            content = _read(path)
            if content is None:
                continue
            if agent == "codex":
                config = tomllib.loads(content)
                servers = config.get("mcp_servers", {})
            else:
                config = _json_object(content)
                servers = config.get("mcpServers", {})
            if _has_server_policy(servers, config):
                raise InstallError("Keep the existing MCP registration and its permissions.")
        except (InstallError, tomllib.TOMLDecodeError, OSError, UnicodeError) as exc:
            raise InstallError(f"Review {path} before installing. {exc}") from exc


def _upsert_json(existing: str | None) -> str:
    data = _json_object(existing) if existing and existing.strip() else {}
    servers = data.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise InstallError("mcpServers must be a JSON object")
    if _has_server_policy(servers, data):
        return existing
    servers["jev-brain"] = _server_entry()
    data["mcpServers"] = servers
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


_NAMES = {"systemone", "jev-brain"}
_COMMANDS = {name + "-mcp" for name in _NAMES}
_MODULES = {"systemone.mcp_server", "jev_brain.mcp_server"}
_POLICY_FIELDS = {
    "disabledMcpServers", "enabledMcpServers", "disabledMcpjsonServers", "enabledMcpjsonServers",
    "allowedMcpServers", "deniedMcpServers", "allowedTools", "disallowedTools", "disabledTools",
}
_POLICY_NAMES = _NAMES | _COMMANDS | {
    f"mcp__{name}{suffix}" for name in _NAMES for suffix in ("", "__use", "__decide", "__health")
}


# Command launchers that run their operand. Each maps to (flags, options taking a
# value, leading operands before the command). Anything else needs manual review.
_LAUNCHERS = {
    "nice": ({"--"}, {"-n", "--adjustment"}, 0),
    "nohup": (set(), set(), 0),
    "time": ({"-p", "-l", "-h", "-a", "-v", "--portability", "--verbose", "--append"},
             {"-o", "-f", "--output", "--format"}, 0),
    "timeout": ({"-v", "--verbose", "--foreground", "--preserve-status"},
                {"-s", "-k", "--signal", "--kill-after"}, 1),
    "caffeinate": ({"-d", "-i", "-m", "-s", "-u"}, {"-t", "-w"}, 0),
    "stdbuf": (set(), {"-i", "-o", "-e", "--input", "--output", "--error"}, 0),
    "setsid": ({"-c", "-f", "-w", "--ctty", "--fork", "--wait"}, set(), 0),
}
# Programs that run another command with syntax or a PATH this planner does not model.
_OPAQUE = {
    "uvx", "pipx", "poetry", "conda", "sh", "dash", "ash", "ksh", "bash", "zsh", "fish", "cmd", "pwsh",
    "powershell", "sudo", "doas", "run0", "xargs", "exec", "command", "arch", "ionice", "taskset", "chrt",
    "flock", "script", "sandbox-exec", "xcrun", "busybox", "toybox", "systemd-run", "firejail", "unbuffer",
    "rlwrap", "watch", "open", "osascript", "launchctl", "chroot", "nsenter", "unshare", "su", "runuser",
}


def _launcher_command(program, args):
    """Return the command a supported launcher runs, or None when its operands are uncertain."""
    flags, valued, operands = _LAUNCHERS[program]
    for arg in args:
        if arg == "--":
            arg = next(args, None)
            if arg is None:
                return None
        elif arg.startswith("-") and arg != "-":
            option, equals, _ = arg.partition("=")
            if arg in flags or (program == "nice" and re.fullmatch(r"-\d+", arg)):
                continue
            if option.startswith("--") and option in valued and equals:
                continue
            if arg in valued:
                if next(args, None) is None:
                    return None
                continue
            if not arg.startswith("--") and arg[:2] in valued:
                continue
            return None
        if operands:
            operands -= 1
            continue
        return arg or None
    return None


def _names_program(arg, cwd, search):
    """True when an argument can name a runnable program: delegation needs its identity."""
    if not arg or arg.startswith("-"):
        return False
    if not cwd.is_absolute() and arg.startswith(("./", "../", ".\\", "..\\")):
        return True
    try:
        return _resolve_program(arg, cwd, search) is not None
    except (OSError, RuntimeError, ValueError):
        return True


def _program_name(path):
    name = path.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return name.removesuffix(".exe")


def _declared_server(path):
    entry = PurePosixPath(path.replace("\\", "/"))
    return (_program_name(path) in _COMMANDS
            or entry.name.casefold() == "mcp_server.py" and entry.parent.name.casefold() in {"jev_brain", "systemone"})


def _literal(path):
    return not (path.startswith("~") or any(char in path for char in ("$", "%", "\x00")))


def _resolve_program(command, cwd, search, *, script=False):
    """Return the selected regular file. Never execute or import configuration."""
    if not _literal(command) or not _literal(str(cwd)):
        return None
    path = Path(command)
    if script or path.is_absolute() or "/" in command or "\\" in command:
        candidates = [cwd / path]
    elif search is None or not _literal(search):
        return None
    else:
        dirs = [cwd / item for item in search.split(os.pathsep)]
        if os.name == "nt":
            dirs.insert(0, cwd)
        candidates = [directory / path for directory in dirs]
    for candidate in candidates:
        if not candidate.is_absolute():
            return None
        if os.name == "nt" and not script and not candidate.suffix:
            # Clients can select different PATHEXT/script or shell handlers.
            # Only an unambiguous native executable can establish identity.
            matches = list(candidate.parent.glob(candidate.name + ".*"))
            if matches:
                if len(matches) != 1 or matches[0].suffix.lower() != ".exe":
                    return None
                candidate = matches[0]
        if candidate.is_file() and (script or os.access(candidate, os.X_OK)):
            return candidate.resolve(strict=True)
    return None


def _file_is_server(file, cwd, search):
    if _declared_server(str(file)):
        return True
    if file.name.casefold() == "mcp_server.py":
        return None
    identity = file.stat()
    if identity.st_nlink == 1:
        return False
    # A hard link has no preferred spelling. Compare device and inode against
    # both installed console entries and the two shipped Python files.
    src = Path(__file__).resolve().parents[1]
    known = [src / package / "mcp_server.py" for package in ("jev_brain", "systemone")]
    dirs = {file.parent, Path(sysconfig.get_path("scripts"))}
    if search is not None and _literal(search):
        dirs.update(cwd / directory for directory in search.split(os.pathsep))
    suffix = ".exe" if os.name == "nt" else ""
    known.extend(directory / (name + suffix) for directory in dirs for name in _COMMANDS)
    for possible in known:
        if possible.is_absolute() and possible.is_file() and os.path.samestat(identity, possible.stat()):
            return True
    return None


def _script_identity(script, cwd, search):
    if _declared_server(str(cwd / script)) or _declared_server(script):
        return True
    file = _resolve_program(script, cwd, search, script=True)
    return _file_is_server(file, cwd, search) if file is not None else None


def _python_server(args, launcher, cwd, search, safe_path):
    """True for a server entry point, False for another program, None for an opaque invocation."""
    for arg in args:
        if arg == "--":
            script = next(args, None)
            return _script_identity(script, cwd, search) if script else None
        if not arg.startswith("-"):
            return _script_identity(arg, cwd, search)
        if launcher == "py" and re.fullmatch(r"-(?:[23](?:\.\d+)?(?:-32|-64)?|V:.+)", arg):
            continue
        if arg == "--check-hash-based-pycs":
            next(args, None)
            continue
        if arg == "-" or arg.startswith("--"):
            return None
        # CPython accepts grouped flags and attached operands, e.g. -Immodule.
        for index, flag in enumerate(arg[1:], start=2):
            if flag in "IP":
                safe_path = True
                continue
            if flag in "bBdEiOqRsSuvx":
                continue
            if flag in "WXm":
                value = arg[index:] or next(args, None)
                if value is None:
                    return None
                if flag == "m":
                    if value in _MODULES:
                        return True
                    # Without safe-path mode, -m looks in the launch directory
                    # first. Only classify a plain, unambiguous source module.
                    if safe_path or not cwd.is_absolute() or not value.isidentifier():
                        return None
                    source = cwd / (value + ".py")
                    if (cwd / value).exists() or any(item != source for item in cwd.glob(value + ".*")):
                        return None
                    return _script_identity(str(source), cwd, search)
                break
            # Inline code and unknown interpreter/launcher options need review.
            return None
    return None


def _server_invocation(command, arguments, cwd, env):
    """Resolve each selected program in its launch context before declaring it unrelated."""
    args = iter(arguments)
    cwd = Path(cwd)  # A relative client working directory has no known absolute base.
    if os.name == "nt":
        # Windows environment keys are case-insensitive. Conflicting spellings
        # or a client-specific extension search order have no portable meaning.
        if len({key.upper() for key in env}) != len(env) or any(key.upper() == "PATHEXT" for key in env):
            return None
        env = {key.upper(): value for key, value in env.items()}
    search = env.get("PATH", os.environ.get("PATH", os.defpath))
    if not isinstance(search, str):
        return None
    scoped_search = "PATH" in env
    safe_path = bool(env.get("PYTHONSAFEPATH", os.environ.get("PYTHONSAFEPATH")))
    wrappers_resolved = True
    while True:
        file = _resolve_program(command, cwd, search)
        if file is not None:
            identity = _file_is_server(file, cwd, search)
            if identity is True:
                return True
            if identity is None:
                wrappers_resolved = False
        if _declared_server(command) or _declared_server(str(cwd / command)):
            if scoped_search and file is None and "/" not in command.replace("\\", "/"):
                return None
            return True
        invoked_as = _program_name(command)
        program = _program_name(str(file)) if file else invoked_as
        if (invoked_as in {"env", "uv"} or invoked_as in _LAUNCHERS) and invoked_as != program:
            # Multicall binaries can dispatch by argv[0]. A positive inner
            # identity preserves policy. An uncertain wrapper cannot clear it.
            program = invoked_as
            wrappers_resolved = False
        if program not in {"env", "uv"} and program not in _LAUNCHERS:
            break
        wrappers_resolved &= file is not None
        if program in _LAUNCHERS:
            command = _launcher_command(program, args)
            if command is None:
                return None
            continue
        if program == "uv":
            if next(args, None) != "run":
                return None
            search = None  # uv selects a project environment, potentially including a new PATH.
            scoped_search = True
        for arg in args:
            if arg == "--":
                arg = next(args, "")
            elif program == "env" and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", arg):
                key, _, value = arg.partition("=")
                if key == "PATH":
                    search, scoped_search = value, True
                elif key == "PYTHONSAFEPATH":
                    safe_path = bool(value)
                continue
            elif program == "uv":
                option, equals, value = arg.partition("=")
                if option in {"--project", "--directory", "--python", "--with", "--package", "--group"}:
                    if not equals:
                        value = next(args, None)
                    if not value:
                        return None
                    if option == "--directory":
                        cwd = cwd / value
                    continue
                if arg in {"--no-sync", "--frozen", "--locked", "--isolated", "--active", "--no-project"}:
                    continue
            if not arg or arg.startswith("-"):
                return None
            command = arg
            break
        else:
            return None
    if re.fullmatch(r"pythonw?(?:\d+(?:\.\d+)*t?)?|py", program):
        identity = _python_server(args, program, cwd, search, safe_path)
    elif program.endswith((".py", ".pyw", ".pyz")):
        # uv run accepts a relative script as a file operand.
        identity = _script_identity(command, cwd, search)
        if search is None and identity is False:
            return False if wrappers_resolved else None
    elif program in _OPAQUE:
        return None
    else:
        # An unrecognised program may itself be a launcher. An operand naming a
        # runnable program leaves the effective command unknown.
        for arg in args:
            if arg in _MODULES or _declared_server(arg) or _names_program(arg, cwd, search):
                return None
        identity = False
    if identity is False and (file is None or not wrappers_resolved):
        return None
    return identity


def _existing_server(servers):
    if not isinstance(servers, dict):
        raise InstallError("Cannot identify the MCP server entries.")
    if _NAMES.intersection(servers):
        return True
    for name, entry in servers.items():
        command = entry.get("command") if isinstance(entry, dict) else None
        if isinstance(entry, dict) and command is None and isinstance(entry.get("url"), str):
            continue
        args = entry.get("args", []) if isinstance(entry, dict) else None
        identity = None
        cwd = entry.get("cwd", "") if isinstance(entry, dict) else None
        if (isinstance(command, str) and command and isinstance(cwd, str)
                and isinstance(args, list) and all(isinstance(v, str) for v in args)):
            env = entry.get("env", {})
            if isinstance(env, dict) and isinstance(env.get("PATH", ""), str):
                try:
                    identity = _server_invocation(command, args, cwd, env)
                except (OSError, RuntimeError, ValueError):
                    identity = None
        if identity is None:
            raise InstallError(f"Review MCP entry {ascii(name)} before installing. Its command may be a wrapped MCP server.")
        if identity:
            return True
    return False


def _references_server(value):
    # Inspect values only inside a recognized policy, never server arguments or env.
    if isinstance(value, dict):
        return any(_references_server(k) or _references_server(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_references_server(item) for item in value)
    if not isinstance(value, str):
        return False
    pattern = value.casefold()
    return (any(pattern.startswith(f"mcp__{name}__") for name in _NAMES)
            or any(fnmatch.fnmatchcase(name, pattern) for name in _POLICY_NAMES))


def _check_policy(scope):
    for key in _POLICY_FIELDS.intersection(scope):
        value = scope[key]
        if key == "allowedMcpServers" or not isinstance(value, (list, dict)) or _references_server(value):
            raise InstallError(f"Existing MCP policy in {key} requires manual installation.")
    permissions = scope.get("permissions", {})
    if not isinstance(permissions, dict):
        raise InstallError("Cannot verify the permissions policy. Install manually.")
    for key in ("allow", "deny", "ask"):
        rules = permissions.get(key, [])
        if not isinstance(rules, list) or _references_server(rules):
            raise InstallError(f"Existing permissions.{key} policy requires manual installation.")


def _has_server_policy(servers, config):
    if _existing_server(servers):
        return True
    _check_policy(config)
    for key in ("projects", "profiles"):
        groups = config.get(key, {})
        if not isinstance(groups, dict):
            raise InstallError(f"Cannot verify MCP policy in {key}. Install manually.")
        for group in groups.values():
            if not isinstance(group, dict):
                raise InstallError(f"Cannot verify MCP policy in {key}. Install manually.")
            _check_policy(group)
            if any(_existing_server(group.get(field, {})) for field in ("mcpServers", "mcp_servers")):
                raise InstallError(f"Existing MCP server in {key} requires manual installation.")
    return False


def _upsert_toml(existing: str) -> str:
    try:
        expected = tomllib.loads(existing)
        servers = expected.setdefault("mcp_servers", {})
        if not isinstance(servers, dict):
            raise InstallError("mcp_servers must be a table.")
        if _has_server_policy(servers, expected):
            return existing
        servers["jev-brain"] = {"command": server_command(), "args": []}
        proposed = existing + ("\n" if existing else "") + _toml_block()
        if tomllib.loads(proposed) != expected:
            raise InstallError("Could not verify the proposed MCP server table.")
        return proposed
    except tomllib.TOMLDecodeError as exc:
        raise InstallError("Cannot add the MCP server safely to this TOML configuration.") from exc
