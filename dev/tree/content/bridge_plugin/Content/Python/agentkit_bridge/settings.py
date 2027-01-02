"""Bridge settings. Pure Python (no `unreal` import)."""

import json
import os
import socket

BRIDGE_VERSION = "10.55"
SERVER_NAME = "agentkit-bridge"
HOST = "127.0.0.1"
DEFAULT_PORT = 8123
MCP_PATH = "/mcp"

# Seconds an HTTP thread waits for the game thread before answering with a tool error.
DEFAULT_TIMEOUT = 60.0
# Time the Slate post-tick callback may spend running queued calls per frame.
TICK_BUDGET_SECONDS = 0.010

# Environment switch: UAK_BRIDGE=0|off|false|no disables the bridge (wins over everything),
# UAK_BRIDGE=1|on|true|yes activates it on a machine that never ran AgentKit setup,
# UAK_BRIDGE=force activates it and also starts it when the editor runs with -unattended.
ENV_SWITCH = "UAK_BRIDGE"
# Optional shared secret: when set in the editor's environment, every request must carry
# "Authorization: Bearer <token>".
ENV_TOKEN = "UAK_BRIDGE_TOKEN"

# How to activate the bridge on a machine where it is idle (logged once by the editor).
ACTIVATION_HINT = ("run AgentKit/agentkit.cmd (or AgentKit/agentkit) once on this machine, "
                   "or set %s=on in the editor's environment" % ENV_SWITCH)


def _worktree_main_dir(project_dir):
    """Map a linked git worktree project dir back to its main-repo project dir, or return project_dir."""
    if not project_dir:
        return project_dir
    try:
        pdir = os.path.abspath(project_dir)
        cur = os.path.realpath(pdir)
    except OSError:
        return project_dir
    if not os.path.isdir(cur):
        cur = os.path.dirname(cur)
    for _ in range(40):
        dg = os.path.join(cur, ".git")
        if os.path.isdir(dg):
            return pdir
        if os.path.isfile(dg):
            try:
                with open(dg, "r", encoding="utf-8", errors="replace") as handle:
                    line = (handle.readline() or "").strip()
            except OSError:
                return pdir
            if not line.lower().startswith("gitdir:"):
                return pdir
            gd = line.split(":", 1)[1].strip()
            if not os.path.isabs(gd):
                gd = os.path.join(cur, gd)
            gd = os.path.realpath(os.path.normpath(gd))
            common = os.path.join(gd, "commondir")
            main_git = ""
            if os.path.isfile(common):
                try:
                    with open(common, "r", encoding="utf-8", errors="replace") as handle:
                        c = handle.read().strip()
                    main_git = os.path.realpath(os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c)))
                except OSError:
                    main_git = ""
            if not main_git and os.path.basename(os.path.dirname(gd)).lower() == "worktrees":
                main_git = os.path.dirname(os.path.dirname(gd))
            if main_git and os.path.isdir(main_git):
                main_root = os.path.dirname(main_git)
                if os.path.isdir(main_root) and os.path.normcase(main_root) != os.path.normcase(cur):
                    try:
                        rel = os.path.relpath(os.path.realpath(pdir), cur)
                        cand = os.path.normpath(os.path.join(main_root, rel))
                        if os.path.isdir(cand):
                            return os.path.abspath(cand)
                    except ValueError:
                        pass
            return pdir
        parent = os.path.dirname(cur)
        if parent == cur:
            return pdir
        cur = parent
    return pdir


def local_dir(project_dir):
    """Unified AgentKit/.local folder (linked git worktrees share the main repo's AgentKit/.local)."""
    if not project_dir:
        return ""
    pdir = os.path.abspath(project_dir)
    main_dir = _worktree_main_dir(pdir)
    if main_dir != pdir and os.path.isdir(os.path.join(main_dir, "AgentKit")):
        return os.path.join(main_dir, "AgentKit", ".local")
    return os.path.join(pdir, "AgentKit", ".local")


def project_config_path(project_dir):
    path = os.path.join(project_dir, "AgentKit", "project.json")
    if not os.path.isfile(path) and project_dir:
        main_dir = _worktree_main_dir(project_dir)
        if main_dir != os.path.abspath(project_dir):
            alt = os.path.join(main_dir, "AgentKit", "project.json")
            if os.path.isfile(alt):
                return alt
    return path


def machine_marker_path(project_dir):
    """Written by AgentKit setup on each machine (gitignored). Its presence is the per-machine
    opt-in: teammates who only sync the project do not get a running bridge."""
    return os.path.join(local_dir(project_dir), "machine.json")


def current_host():
    try:
        return socket.gethostname() or ""
    except (OSError, UnicodeError):
        return ""


def marker_host_mismatch(marker_path, host=None):
    """The host named in machine.json when it is not this machine, else ''.

    Defence in depth for a marker that was versioned by mistake: setup records the machine's
    hostname ("host") and a marker from another machine does not activate the bridge. A marker
    without "host" (older setup) or one we cannot read still counts as this machine's.
    """
    try:
        with open(marker_path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    recorded = data.get("host") if isinstance(data, dict) else None
    if not isinstance(recorded, str) or not recorded.strip():
        return ""
    here = current_host() if host is None else host
    if not here or recorded.strip().lower() == here.strip().lower():
        return ""
    return recorded.strip()


def marker_from_setup(marker_path):
    """False when machine.json is readable JSON that AgentKit setup cannot have written.

    Every setup version writes "python" (and "host" since the bridge has been gated). A file with neither is
    not the opt-in: older `uak` versions created it to cache the engine path, and uak's hints tell people to
    write engine_root there by hand. A marker we cannot read still counts, as in marker_host_mismatch.
    """
    try:
        with open(marker_path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return True
    return isinstance(data, dict) and ("python" in data or "host" in data)


def _lookup(data, dotted):
    """Read `a.b` from nested {"a": {"b": ..}} or from a flat {"a.b": ..} key."""
    if not isinstance(data, dict):
        return None
    if dotted in data:
        return data[dotted]
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def parse_port(value):
    """Return a valid port (0 = OS-assigned, used by tests) or None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if 0 <= port <= 65535:
        return port
    return None


def load_project_config(project_dir):
    """Read the bridge settings from <ProjectDir>/AgentKit/project.json.

    Returns a dict: port, link, path, found, warnings (list of str).
    A missing or broken file is not fatal: the defaults are used.
    """
    path = project_config_path(project_dir) if project_dir else ""
    cfg = {"port": DEFAULT_PORT, "link": "", "path": path, "found": False, "warnings": []}
    if not path or not os.path.isfile(path):
        return cfg
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        cfg["warnings"].append("could not read %s (%s); using port %d" % (path, exc, DEFAULT_PORT))
        return cfg
    cfg["found"] = True
    raw_port = _lookup(data, "editor.port")
    if raw_port is not None:
        port = parse_port(raw_port)
        if port is None:
            cfg["warnings"].append("invalid editor.port %r in %s; using %d" % (raw_port, path, DEFAULT_PORT))
        else:
            cfg["port"] = port
    link = _lookup(data, "editor.link")
    if isinstance(link, str):
        cfg["link"] = link.strip().lower()
    return cfg


def env_switch(environ=None):
    """'off', 'on', 'force' or '' from the UAK_BRIDGE environment variable."""
    value = (environ if environ is not None else os.environ).get(ENV_SWITCH, "")
    value = value.strip().lower()
    if value in ("0", "off", "false", "no", "disable", "disabled"):
        return "off"
    if value in ("1", "on", "true", "yes", "enable", "enabled"):
        return "on"
    if value == "force":
        return "force"
    return ""


def env_token(environ=None):
    """The UAK_BRIDGE_TOKEN shared secret, or '' when none is set."""
    return (environ if environ is not None else os.environ).get(ENV_TOKEN, "").strip()


def activation(project_dir, environ=None):
    """Should the bridge serve on this machine? Returns (active, reason).

    Off unless this machine ran AgentKit setup for the project (AgentKit/.local/machine.json)
    or UAK_BRIDGE=on|force. UAK_BRIDGE=off is checked by the caller first and always wins.
    """
    switch = env_switch(environ)
    if switch == "off":
        return False, "disabled by the %s environment variable" % ENV_SWITCH
    if switch in ("on", "force"):
        return True, "enabled by %s=%s" % (ENV_SWITCH, switch)
    if project_dir and os.path.isfile(machine_marker_path(project_dir)):
        if not marker_from_setup(machine_marker_path(project_dir)):
            return False, ("idle: AgentKit/.local/machine.json was not written by AgentKit setup (it only caches the "
                           "engine path). To use the MCP bridge here, %s, then restart the editor" % ACTIVATION_HINT)
        other = marker_host_mismatch(machine_marker_path(project_dir))
        if other:
            return False, ("idle: AgentKit/.local/machine.json was written on another machine (%s); it must "
                           "not be versioned. To use the MCP bridge here, %s, then restart the editor"
                           % (other, ACTIVATION_HINT))
        return True, "AgentKit setup ran on this machine"
    return False, ("idle: AgentKit setup has not run on this machine (no AgentKit/.local/machine.json). "
                   "To use the MCP bridge here, " + ACTIVATION_HINT + ", then restart the editor")


def command_line_has(command_line, switch):
    """True if `-switch` appears as its own token in the command line (case-insensitive)."""
    wanted = "-" + switch.lower()
    for token in (command_line or "").split():
        token = token.strip().strip('"').lower()
        if token == wanted or token.startswith(wanted + "="):
            return True
    return False
