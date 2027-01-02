# ---- the MCP client files setup writes, and which of their entries reach the Unreal editor --------------------------
# (agent, path relative to the folder agents are opened in, format, key of the table that holds the servers). The same
# list as the "mcp" entries of setup's adapters (test_60.py compares them). Epic's GenerateClientConfig writes the
# first five itself, next to the .uproject on a launcher build.
MCP_CLIENT_FILES = (
    ("claude", ".mcp.json", "json", "mcpServers"),
    ("codex", ".codex/config.toml", "toml", "mcp_servers"),
    ("copilot", ".vscode/mcp.json", "json", "servers"),
    ("copilot", ".mcp.json", "json", "mcpServers"),
    ("cursor", ".cursor/mcp.json", "json", "mcpServers"),
    ("gemini", ".gemini/settings.json", "json", "mcpServers"),
    ("antigravity", ".agents/mcp_config.json", "json", "mcpServers"),
    ("devin", ".devin/mcp_config.json", "json", "mcpServers"),
    ("opencode", "opencode.json", "json", "mcp"),
    ("kilo", ".kilo/kilo.jsonc", "json", "mcp"),
    ("kiro", ".kiro/settings/mcp.json", "json", "mcpServers"),
    ("junie", ".junie/mcp/mcp.json", "json", "mcpServers"),
    ("factory", ".factory/mcp.json", "json", "mcpServers"),
    ("augment", ".augment/settings.json", "json", "mcpServers"),
    ("amp", ".amp/settings.json", "json", "amp.mcpServers"),
    ("qwen", ".qwen/settings.json", "json", "mcpServers"),
)
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1", "0.0.0.0")
_LOOPBACK_URL_RX = _rx(r"https?://(\[[^\]\s]*\]|[^/:\s\"']+):(\d{1,5})(?=[/?#\s\"']|$)", re.I)
_JSON_COMMENT_RX = _rx(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)


def loads_json_lenient(text):
    """JSON as agents' config files hold it: // and /* */ comments and trailing commas are allowed (.jsonc files,
    VS Code's mcp.json). Raises ValueError like json.loads."""
    try:
        return json.loads(text)
    except ValueError:
        plain = _JSON_COMMENT_RX.sub(lambda m: m.group(1) or "", text)
        return json.loads(_JSON_TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), plain))


def loopback_ports(value):
    """Every port of an http(s) URL on this machine found anywhere in an MCP entry, in order: its url, httpUrl or
    serverUrl, an argument of a stdio proxy, the entry Epic's proxy installer keeps under _upstreamEntry."""
    out = []
    if isinstance(value, str):
        for m in _LOOPBACK_URL_RX.finditer(value):
            host = m.group(1).lower()
            if (host in _LOOPBACK_HOSTS or host.startswith("127.")) and 0 < int(m.group(2)) < 65536:
                out.append(int(m.group(2)))
    elif isinstance(value, dict):
        for item in value.values():
            out.extend(loopback_ports(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(loopback_ports(item))
    return out


def _mentions(value, word):
    """True when `word` is a key or part of a text anywhere inside an MCP entry (lower case compare)."""
    if isinstance(value, str):
        return word.lower() in value.lower()
    if isinstance(value, dict):
        return any(word.lower() in str(k).lower() or _mentions(v, word) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_mentions(v, word) for v in value)
    return False


def _toml_mcp_servers(text, table):
    """{server name: {key: text value}} of the [<table>.<name>] tables in a TOML file (Codex), read line by line: enough
    for the url, command and args lines an MCP entry has."""
    servers, current = {}, None
    head = re.compile(r'^\[\s*%s\s*\.\s*(?:"([^"]+)"|\'([^\']+)\'|([A-Za-z0-9_-]+))\s*(?:\.[^\]]*)?\]\s*(?:#.*)?$'
                      % re.escape(table))
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("["):
            m = head.match(line)
            current = (m.group(1) or m.group(2) or m.group(3)) if m else None
            if current is not None:
                servers.setdefault(current, {})
            continue
        if current is None or not line or line.startswith("#") or "=" not in line:
            continue
        key, _sep, value = line.partition("=")
        servers[current][key.strip().strip("\"'")] = value.strip()
    return servers


def mcp_file_servers(path, fmt, table):
    """{server name: its entry} of one MCP client file, or None when the file is missing or cannot be read. A stray
    _upstreamEntry beside the servers (where Epic's proxy installer may put the entry it replaced) is returned under
    that name, so its port is seen."""
    try:
        text = read_text(path)
    except (OSError, IOError, ValueError):
        return None
    if fmt == "toml":
        return _toml_mcp_servers(text, table)
    try:
        doc = loads_json_lenient(text)
    except (ValueError, RecursionError, MemoryError):       # also a file nested too deep to read
        return None
    if not isinstance(doc, dict):
        return None
    node = doc.get(table)                       # a dotted key such as "amp.mcpServers" is one key
    if not isinstance(node, dict):
        node = {}
    servers = dict((str(k), v) for k, v in node.items())
    if EDITOR_PROXY_MARK in doc and EDITOR_PROXY_MARK not in servers:
        servers[EDITOR_PROXY_MARK] = doc[EDITOR_PROXY_MARK]
    return servers


def editor_mcp_entries(servers, editor_port=None):
    """The entries of one MCP client file that reach the Unreal editor, as dicts {name, ports, proxy, why}: a server
    named like the editor's (unreal-mcp, unreal-mcp-proxy, unreal-mcp-5-8), Epic's proxy (it runs unreal_mcp_proxy or
    keeps an _upstreamEntry), or any entry with a URL on this machine at the project's editor port. `ports` are the
    ports its URLs name (for a proxy: the editor's port behind it)."""
    out = []
    stray = loopback_ports(servers.get(EDITOR_PROXY_MARK)) if isinstance(servers, dict) else []
    for name, entry in (servers or {}).items():
        if name == EDITOR_PROXY_MARK:
            continue
        ports = loopback_ports(entry)
        proxy = _mentions(entry, EDITOR_PROXY_MARK) or _mentions(entry, EDITOR_PROXY_PROGRAM) or \
            _server_key(name).replace("_", "-") == EDITOR_PROXY_SERVER
        if proxy and not ports:
            ports = list(stray)
        if proxy:
            why = "Epic's MCP proxy"
        elif editor_server_name(name):
            why = "named like the editor's MCP server"
        elif editor_port and editor_port in ports:
            why = "points at the editor's port %d" % editor_port
        else:
            continue
        out.append({"name": name, "ports": ports, "proxy": bool(proxy), "why": why})
    return out


# ---- MCP servers the owner lets the read-only roles use (6.1: setup's --readonly-mcp) --------------------------------
# The read-only roles (code reviewer, Kit Doctor) get no MCP tool of their own unless the owner names a server for them
# at setup. Such a server is never the editor's, whatever it is called: setup refuses it, and `uak hook` checks it again
# at every call, because an entry can be changed after setup. Setup loads these functions from this file (editorlink
# kit_uak), so setup, the hook and `uak doctor` judge an entry the same way.
# READONLY_MCP_FORMS: how an agent names every tool of one MCP server in a read-only role's tool list, from that
# agent's own documentation: Claude Code `mcp__<server>__*` (code.claude.com/docs/en/sub-agents, "Give the subagent
# every tool from one server"; the server written as in its tool names: characters other than letters, digits, "-"
# and "_" become "_", docs/en/permissions "MCP"), GitHub Copilot `<server>/*` (docs.github.com copilot reference
# custom-agents-configuration), Gemini CLI `mcp_<server>_*` (geminicli docs/core/subagents; Gemini CLI reads the
# server's name up to the first "_" and compares it exactly, so a name with "_" cannot be given). No other agent
# documents a way: Antigravity's read-only roles have inheritMcp false and its `mcpServers` field takes server
# definitions, not names. Devin's and Kiro's own pages could not be read for 6.1 (their sites refused the connection),
# so their read-only roles get no server either (READONLY_MCP_UNCHECKED), and setup says that much and no more.
# adapters.READONLY_MCP_FORMS is the same table (test_60.py compares them).
READONLY_MCP_FORMS = {"claude": "mcp__{server}__*", "copilot": "{server}/*", "gemini": "mcp_{server}_*"}
READONLY_MCP_UNCHECKED = ("devin", "kiro")
EPIC_MCP_DEFAULT_PORT = 8000                    # Epic's MCP server listens there unless its settings say otherwise
# words in a tool name of an allowed server that say it sends, changes or runs something there, beside the ones
# tool_name_effect knows (a ticket or chat server: send_message, post_comment, assign_issue, run_query)
_READONLY_MCP_ASK_WORDS = frozenset(("send", "post", "publish", "comment", "reply", "assign", "close", "reopen",
                                     "merge", "approve", "upload", "submit", "transition", "archive", "notify",
                                     "invite", "share", "run", "exec", "execute", "trigger", "deploy", "start",
                                     "stop", "cancel", "push", "transfer", "pay", "book", "schedule", "mark", "set"))
# 6.1 round 2: on an allowed server only a tool whose name reads as a read passes without a question (the role's text
# says "use them only to read"). Its name begins with one of these words (after the server's own name, as in
# jira_get_issue), tool_name_effect calls it a read, no part of it (get_or_create, find_and_replace) begins with a word
# that changes something, and none of the words that only ever mean a change is anywhere in it. Every other name is
# asked about; the editor's tools are refused.
_READONLY_MCP_READ_FIRST = frozenset((
    "get", "list", "search", "find", "read", "describe", "query", "fetch", "retrieve", "view", "show", "lookup",
    "look", "inspect", "browse", "count", "status", "info", "exists", "is", "has", "can", "check", "grep", "diff",
    "compare", "validate", "explain", "summarize", "ping", "help", "whoami"))
_READONLY_MCP_CHANGE_FIRST = _READONLY_MCP_ASK_WORDS | frozenset((
    "set", "save", "delete", "remove", "rename", "duplicate", "create", "spawn", "destroy", "import", "reimport", "add",
    "modify", "move", "replace", "consolidate", "fixup", "attach", "detach", "paste", "apply", "write", "submit",
    "revert", "checkout", "checkin", "exit", "quit", "update", "edit", "toggle", "enable", "disable", "reset",
    "insert", "connect", "disconnect", "bind", "unbind", "register", "unregister", "undo", "redo", "generate",
    "convert", "clear", "drop", "truncate", "purge", "wipe", "erase", "kill", "restart", "reboot", "shutdown",
    "revoke", "grant", "upsert", "put", "patch", "sync", "resolve", "lock", "unlock", "fork", "rollback", "restore",
    "store", "forget", "unpublish", "change", "append", "fix", "click", "fill", "press", "drag", "navigate",
    "install", "uninstall", "commit", "copy", "clone", "invoke", "perform", "evaluate", "eval", "login", "logout",
    "authorize", "subscribe", "unsubscribe", "vote", "acknowledge", "snooze", "mute", "escalate", "accept",
    "reject", "dispatch", "emit", "enqueue", "retry", "rerun", "replay", "resume", "pause", "suspend", "terminate",
    "provision", "overwrite"))
_READONLY_MCP_CHANGE_ANYWHERE = frozenset(("drop", "truncate", "purge", "wipe", "erase", "kill", "revoke", "grant",
                                           "upsert", "overwrite", "rollback", "unpublish", "publish", "send",
                                           "execute", "exec"))
_READONLY_MCP_NAME_RX = _rx(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def claude_server_spelling(name):
    """An MCP server's name as Claude Code writes it inside its tool names (docs/en/permissions, "MCP": characters such
    as "." or spaces become "_")."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(name or ""))


def readonly_mcp_name_problem(name, agent=None):
    """Why `name` cannot be an MCP server the read-only roles may use, in plain words, or "". With `agent`: also why
    that agent cannot be given it (READONLY_MCP_FORMS)."""
    if not isinstance(name, str) or not name.strip():
        return "the name is empty"
    if re.search(r"[*?\[\]{}]", name):
        return "a wildcard is never allowed: name each server"
    if editor_server_name(name) or name == EDITOR_PROXY_MARK or "unrealmcp" in re.sub(r"[\W_]", "", name.lower()):
        return "it is named like the Unreal editor's MCP server, which stays closed to read-only roles"
    if not _READONLY_MCP_NAME_RX.match(name):
        return ("AgentKit takes only names made of letters, digits, '-', '_' and '.' (rename the entry in your MCP "
                "files to use it)")
    if agent is not None and agent not in READONLY_MCP_FORMS:
        if agent in READONLY_MCP_UNCHECKED:
            return ("AgentKit could not read its documentation to check whether a role's tool list can name one MCP "
                    "server")
        return "its documentation gives no way to name one MCP server in a role's tool list"
    if agent == "gemini" and "_" in name:
        return "Gemini CLI reads a server name only up to its first '_', so a name with '_' cannot be given there"
    return ""


# 6.1 round 2: an address is judged by what it can reach, not by how it is written. Where a URL's host or port is a
# variable (Claude Code's ${VAR} and ${VAR:-default}, Gemini CLI's $VAR, VS Code's ${input:..} and ${env:..},
# OpenCode's {env:..}, Windows' %VAR%), AgentKit cannot tell where it goes, so it is never given. A host that may be
# this computer (every loopback spelling, any IPv6 or plain-number address, a name without a dot such as the PC's or a
# container's, *.local, *.internal, *.localhost, wildcard-DNS names such as lvh.me, localtest.me or *.nip.io, the
# PC's own name and the names the hosts file gives) is the editor's when it names an editor port. Wider than
# loopback_ports on purpose: it only refuses more.
_ADDR_URL_RX = _rx(r"(?<![A-Za-z0-9+.-])(https?|wss?)://([^/?#\s\"'\\]*)", re.I)
_ADDR_BARE_RX = _rx(r"(?<![\w.:/@\[\]%$-])(\[[0-9A-Fa-f:.%]+\]|[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
                           r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.?):(\d{1,5})(?![\w.:])")
_ADDR_VAR_RX = _rx(r"\$\{|\$[A-Za-z_]|%[A-Za-z_]\w*%|\{\s*env\s*:|\{\{")
_ADDR_VAR_NAME_RX = _rx(r"\$\{\s*(?:[A-Za-z]+\s*:\s*)?([A-Za-z_][\w.-]*)|\$([A-Za-z_]\w*)|%([A-Za-z_]\w*)%|"
                               r"\{\s*env\s*:\s*([A-Za-z_]\w*)\s*\}")
_ADDR_VAR_BARE_RX = _rx(r"(?:\$\{[^}]*\}|\$[A-Za-z_]\w*|%[A-Za-z_]\w*%)\s*:\s*\d{1,5}(?!\d)|"
                               r"[\w.\]-]:(?:\$\{|\$[A-Za-z_]|%[A-Za-z_]\w*%)")
_ADDR_WORDS = frozenset(("url", "uri", "urls", "host", "hostname", "port", "addr", "address", "endpoint", "baseurl"))
_ADDR_KEYS = ("url", "httpurl", "serverurl", "uri", "endpoint", "baseurl")
_HERE_NAMES = ("localhost", "localtest.me", "lvh.me", "vcap.me", "localho.st", "traefik.me", "nip.io", "sslip.io",
               "xip.io")
_HERE_SUFFIXES = tuple("." + n for n in _HERE_NAMES) + (".local", ".internal", ".localdomain", ".lan", ".home",
                                                         ".home.arpa")
_OWN_HOST_NAMES = []


def own_host_names():
    """This computer's own names, lower case: its host name (and the part before the first dot), and every name the
    hosts file gives a loopback address. Read once."""
    if not _OWN_HOST_NAMES:
        names = set()
        try:
            host = socket.gethostname().lower().rstrip(".")
            names.update([host, host.split(".")[0]])
        except (OSError, socket.error, ValueError):
            pass
        root = os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT") or "C:\\Windows"
        for path in ("/etc/hosts", os.path.join(root, "System32", "drivers", "etc", "hosts")):
            try:
                if os.path.isfile(path) and os.path.getsize(path) < 4 * 1024 * 1024:
                    for line in read_text(path).splitlines():
                        words = line.split("#", 1)[0].split()
                        addr = words[0].lower() if words else ""
                        if addr.startswith(("127.", "fe80")) or addr in ("::1", "0.0.0.0", "::"):
                            names.update(w.lower().rstrip(".") for w in words[1:])
            except (OSError, IOError, ValueError):
                continue
        _OWN_HOST_NAMES.append(frozenset(n for n in names if n))
    return _OWN_HOST_NAMES[0]


def host_may_be_here(host):
    """True when an address's host may be this computer (see above), so a URL there at an editor port may be the
    Unreal editor."""
    h = str(host or "").lower().strip().rstrip(".")
    if not h or h.startswith("[") or ":" in h or "%" in h:
        return True                                 # empty, any IPv6 address, or a host written in %-escapes
    if h in _LOOPBACK_HOSTS or h in _HERE_NAMES or h.endswith(_HERE_SUFFIXES) or h.startswith("127."):
        return True
    if re.match(r"^(0x[0-9a-f]+|\d+)(\.\S*)?$", h):
        return True                                 # a plain-number address in any form (127.1, 0x7f000001, 10.0.0.5)
    return "." not in h or h in own_host_names()


def _addr_split(authority, scheme):
    """(host, port) of a URL's authority without variables; port is the scheme's default when none is written."""
    authority = authority.rsplit("@", 1)[-1]
    if authority.startswith("["):
        host, _sep, rest = authority.partition("]")
        host += "]"
        port = rest[1:] if rest.startswith(":") else ""
    elif ":" in authority:
        host, _sep, port = authority.rpartition(":")
    else:
        host, port = authority, ""
    if not port:
        port = "443" if scheme.lower() in ("https", "wss") else "80"
    return host, (int(port) if port.isdigit() and 0 < int(port) < 65536 else 0)


def entry_addresses(value, key=""):
    """Every address in an MCP entry, as (host, port, text): URLs (http, https, ws, wss) and bare host:port texts
    (a stdio gateway's argument), anywhere in it. host is None for an address whose host or port is a variable (or a
    url field that is one), so where it goes is not known."""
    out = []
    if isinstance(value, str):
        for m in _ADDR_URL_RX.finditer(value):
            if _ADDR_VAR_RX.search(m.group(2)):
                out.append((None, 0, m.group(0)))
            else:
                host, port = _addr_split(m.group(2), m.group(1))
                out.append((host, port, m.group(0)))
        rest = _ADDR_URL_RX.sub(" ", value)
        for m in _ADDR_BARE_RX.finditer(rest):
            if 0 < int(m.group(2)) < 65536:
                out.append((m.group(1), int(m.group(2)), m.group(0)))
        for m in _ADDR_VAR_BARE_RX.finditer(rest):
            out.append((None, 0, m.group(0)))
        named = [next(g for g in m.groups() if g) for m in _ADDR_VAR_NAME_RX.finditer(value)]
        if any(set(w.lower() for w in _TOOL_WORDS_RX.findall(n.replace("_", " ").replace("-", " ").replace(".", " ")))
               & _ADDR_WORDS for n in named) or \
                (key.lower() in _ADDR_KEYS and _ADDR_VAR_RX.search(value) and not _ADDR_URL_RX.match(value.strip())):
            out.append((None, 0, value.strip()[:80]))
    elif isinstance(value, dict):
        for k, item in value.items():
            out.extend(entry_addresses(item, str(k)))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(entry_addresses(item, key))
    return out


def readonly_mcp_entry_problem(name, entry, editor_ports=()):
    """Why the MCP entry `name` (one entry of an agent's MCP file) reaches, or may reach, the Unreal editor, in plain
    words, or "". Such an entry is never given to a read-only role: a name like the editor's, Epic's MCP proxy
    (editor_mcp_entries), a command that runs `uak mcp-proxy` (it passes calls on to the editor) or mentions
    unreal-mcp, an address filled in later from a variable, or an address that may be this computer at one of
    `editor_ports` (the project's editor port, Epic's default port and the ports the editor's entries name)."""
    for found in editor_mcp_entries({name: entry}):
        return found["why"]
    text = json.dumps(entry, sort_keys=True) if not isinstance(entry, str) else entry
    if _mentions(entry, "mcp-proxy") and re.search(r"(?<![a-z0-9])uak(?:\.cmd|\.py)?(?![a-z0-9])", text, re.I):
        return "it runs `uak mcp-proxy`, which passes calls on to the editor"
    if "unrealmcp" in re.sub(r"[\W_]", "", text.lower()):
        return "its command or address mentions unreal-mcp"
    ports = set(editor_ports or ())
    found = entry_addresses(entry)
    for host, _port, shown in found:
        if host is None:
            return ("its address is filled in later (`%s`), so AgentKit cannot tell whether it is the Unreal editor: "
                    "write the address out in the entry to use it" % shown)
    for host, port, _shown in found:
        if port in ports and host_may_be_here(host):
            h = host.lower().rstrip(".")
            if h in _LOOPBACK_HOSTS or h == "localhost" or h.startswith("127."):
                return "it points at port %d on this computer, where the Unreal editor's MCP server listens" % port
            return ("it points at port %d of `%s`, which may be this computer, where the Unreal editor's MCP server "
                    "listens" % (port, host))
    return ""


def claude_skips_entry(entry):
    """True for a Claude Code .mcp.json entry that Claude Code skips: one with no "type" and no "command" (a "url"
    alone; Claude Code 2.1.327: 'has a "url" but no "type"; add "type": "http" ... to this entry')."""
    return isinstance(entry, dict) and not entry.get("type") and not entry.get("command")


def claude_own_mcp_entries(dirs):
    """{server name: [(where, entry)]} of the MCP servers in Claude Code's own config file (~/.claude.json, also below
    CLAUDE_CONFIG_DIR): `mcpServers` at the top (user scope, every project) and projects[<folder>].mcpServers for the
    folders in `dirs` (local scope, the default of `claude mcp add`). Claude Code uses such a server before the
    project's .mcp.json entry of the same name. A file that is missing, too big or unreadable counts as empty."""
    out = {}
    here = set(os.path.normcase(os.path.realpath(d)) for d in dirs)
    seen = set()
    for folder in (os.environ.get("CLAUDE_CONFIG_DIR") or "", os.path.expanduser("~")):
        path = os.path.normcase(os.path.realpath(os.path.join(folder, ".claude.json"))) if folder else ""
        if not path or path in seen:
            continue
        seen.add(path)
        try:
            if not os.path.isfile(path) or os.path.getsize(path) > 16 * 1024 * 1024:
                continue
            doc = loads_json_lenient(read_text(path))
        except (OSError, IOError, ValueError, RecursionError, MemoryError):
            continue
        if not isinstance(doc, dict):
            continue
        tables = [("user", doc.get("mcpServers"))]
        projects = doc.get("projects")
        for key, node in (projects.items() if isinstance(projects, dict) else []):
            if isinstance(node, dict) and os.path.normcase(os.path.realpath(str(key))) in here:
                tables.append(("local", node.get("mcpServers")))
        for where, table in tables:
            for name, entry in (table.items() if isinstance(table, dict) else []):
                out.setdefault(str(name), []).append((where, entry))
    return out


def readonly_mcp_servers(dirs):
    """{server name: [(file as agents name it, agent ids that read it, entry)]} of every MCP client file
    (MCP_CLIENT_FILES) in `dirs`, each file once."""
    out, seen = {}, set()
    for d in dirs:
        for _agent, rel, fmt, table in MCP_CLIENT_FILES:
            path = os.path.normcase(os.path.realpath(os.path.join(d, *rel.split("/"))))
            if path in seen:
                continue
            seen.add(path)
            servers = mcp_file_servers(path, fmt, table)
            readers = tuple(a for a, r, _f, _t in MCP_CLIENT_FILES if r == rel)
            for name, entry in (servers or {}).items():
                if name != EDITOR_PROXY_MARK:
                    out.setdefault(name, []).append((rel, readers, entry))
    return out


def readonly_mcp_editor_ports(servers, editor_port=None):
    """The ports that lead to the editor, for readonly_mcp_entry_problem: the project's editor port, Epic's default
    port, and every port an editor entry of the project's MCP files names (a proxy, a further editor)."""
    ports = set([EPIC_MCP_DEFAULT_PORT])
    if isinstance(editor_port, int) and editor_port > 0:
        ports.add(editor_port)
    for name, places in (servers or {}).items():
        for _rel, _readers, entry in places:
            for found in editor_mcp_entries({name: entry}, editor_port if isinstance(editor_port, int) else None):
                ports.update(found["ports"])
    return ports


def readonly_mcp_review(names, servers, editor_port=None):
    """[{name, problem, found, files}] for the names the owner allowed: `problem` is why the name or one of its
    entries is never given to a read-only role ("" when none), `found` whether any MCP file holds it, `files` the
    files that do (as agents name them)."""
    ports = readonly_mcp_editor_ports(servers, editor_port)
    out = []
    for name in names or []:
        problem = readonly_mcp_name_problem(name)
        places = servers.get(name, []) if isinstance(name, str) else []
        if not problem:
            for _rel, _readers, entry in places:
                problem = readonly_mcp_entry_problem(name, entry, ports)
                if problem:
                    break
        out.append({"name": name, "problem": problem, "found": bool(places),
                    "files": [rel for rel, _readers, _entry in places]})
    return out


def readonly_mcp_reads(tool, server=""):
    """True when an allowed server's tool name reads as a read and nothing else (see _READONLY_MCP_READ_FIRST)."""
    name = str(tool or "")
    for prefix in (server, claude_server_spelling(server)):
        if prefix and name.lower().startswith(prefix.lower() + "_") and len(name) > len(prefix) + 1:
            name = name[len(prefix) + 1:]
            break
    words = [w.lower() for w in _TOOL_WORDS_RX.findall(name.replace("_", " ").replace("-", " ").replace(".", " "))]
    if not words or words[0] not in _READONLY_MCP_READ_FIRST:
        return False
    effect = tool_name_effect(name)         # "unknown" for a read word it does not know itself (fetch, view)
    if effect in ("write", "code", "gate") or effect == "unknown" and (
            words[0] in _TOOL_READ_WORDS or set(words[1:]) & _TOOL_STRONG_WRITE_WORDS):
        return False
    if set(words) & _READONLY_MCP_CHANGE_ANYWHERE:
        return False
    return not any(words[i + 1] in _READONLY_MCP_CHANGE_FIRST for i, w in enumerate(words[:-1])
                   if w in _TOOL_JOIN_WORDS)


def readonly_mcp_editor_tool(tool):
    """True for a tool name that only the Unreal editor's MCP server (Epic's or AgentKitBridge) serves, whatever its
    arguments: Epic's call_tool, list_toolsets, describe_toolset(s), describe_tools, execute_python and any other
    execute_*, a toolset's own tool with tool search off (<Toolset>.<Tool>, Claude Code: <Toolset>_<Tool>; Python
    toolsets such as geometry_toolset.geometry_ops.GeometryTools), and the bridge's ue_* tools. On a server the owner
    allowed for the read-only roles, such a tool means the server is the editor, so it is refused."""
    name = str(tool or "")
    if name in ("call_tool",) + EDITOR_META_READ_TOOLS + READONLY_EDITOR_TOOLS + EDITOR_GATE_TOOLS + \
            EDITOR_CODE_TOOLS + EDITOR_WRITE_TOOLS or name.lower().startswith("execute_"):
        return True
    return "toolset" in name.lower() or bool(re.search(r"[A-Za-z0-9]Tools[._]", name))


def editor_like_call(call):
    """True when an MCP call is shaped like one to the Unreal editor, whatever its server is called: one of
    AgentKitBridge's ue_* tools, Epic's call_tool with a toolset and a tool name, Epic's listing and script tools, or
    a tool named <Toolset>.<Tool> (tool search off; Claude Code spells it <Toolset>_<Tool>)."""
    tool = call.mcp_tool or ""
    if tool in READONLY_EDITOR_TOOLS + EDITOR_GATE_TOOLS + EDITOR_CODE_TOOLS + EDITOR_WRITE_TOOLS:
        return True
    if tool in EDITOR_META_READ_TOOLS or tool in ("execute_python", "execute_tool_script"):
        return True
    if tool == "call_tool" and any(k in call.input for k in ("toolset_name", "toolset", "tool_name")):
        return True
    return bool(re.match(r"^(?:[A-Za-z0-9]+(?:Tools|Toolsets?)[._])+\w", tool))


def claude_temp_dirs():
    """7.94, from a session report: 45 questions in one session, 36 of them for scratch scripts Claude Code wrote with
    its file tools into its own session scratch folder, which Claude Code tells it to use for temporary files and which
    is under the computer's temp folder (CLAUDE_CODE_TMPDIR, else the system's: Claude Code adds claude-<uid> on
    Unix and claude on Windows; code.claude.com/docs/en/env-vars). A file tool writing there was "outside the
    project" and asked about, while a shell command writing the same file passed. Claude Code's own temp folder
    is its notebook, like its plans and auto memory (own_data_dirs): only that folder, never the rest of the temp
    folder. On macOS Claude Code uses /tmp, not $TMPDIR."""
    bases = [os.environ.get("CLAUDE_CODE_TMPDIR") or "", tempfile.gettempdir()]
    if sys.platform == "darwin":
        bases.append("/tmp")
    out = []
    for base in bases:
        if not base or not os.path.isabs(base):
            continue
        for real in {os.path.normcase(os.path.abspath(base)), os.path.normcase(os.path.realpath(base))}:
            for name in ("claude-*", "claude"):
                d = os.path.join(real, name)
                if d not in out:
                    out.append(d)
    return out


# 6.2: places outside the project where a shell write is asked about (everywhere else outside the project a shell
# write passes, because agents keep scratch files there). Kept short on purpose: the folders where the agent
# programs keep their own settings, hooks and MCP servers, the files a shell or git runs at every start, and /etc.
_AGENT_HOME_DIRS = (".claude", ".gemini", ".cursor", ".copilot", ".codex", ".qwen", ".factory")
_AGENT_HOME_FILES = (".claude.json",)
_SHELL_START_FILES = (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc", ".zprofile", ".zshenv",
                      ".zlogin", ".gitconfig")


_HOME_PREFIX_RX = _rx(r"^[\"']?(?:~|\$HOME\b|\$\{HOME\}|\$env:(?:USERPROFILE|HOME)\b|\$\{env:(?:USERPROFILE|HOME)\}|"
                             r"%USERPROFILE%|%HOME%)(?=[/\\]|[\"']?$)", re.I)


def _expand_home(path):
    """A shell write target with the home folder written out when it starts with ~, $HOME, $env:USERPROFILE or
    %USERPROFILE% (a shell fills these in before the program sees the path; ~name is left as it is)."""
    m = _HOME_PREFIX_RX.match(path)
    if not m:
        return path
    home = os.path.expanduser("~")
    if not os.path.isabs(home):
        return path
    rest = path[m.end():].rstrip("\"'")
    if os.sep == "/" and rest.startswith("\\"):
        rest = rest.replace("\\", "/")           # $HOME\.claude\settings.json in a PowerShell line
    return home + rest


def outside_guarded(full):
    """What the place `full` (an absolute path outside the project) is, when a shell write there is asked about:
    a short description for the reason, or "". See _AGENT_HOME_DIRS."""
    norm = os.path.normcase(os.path.normpath(full))
    homes = [os.path.expanduser("~")]
    homes += [os.path.realpath(h) for h in homes]
    for home in homes:
        if not home or not os.path.isabs(home):
            continue
        home = os.path.normcase(os.path.normpath(home)).rstrip(os.sep)
        if not norm.startswith(home + os.sep):
            continue
        parts = norm[len(home) + 1:].split(os.sep)
        first = parts[0].lower()
        goose_home = len(parts) >= 2 and first == ".config" and parts[1].lower() == "goose"
        if first in _AGENT_HOME_DIRS or goose_home or (len(parts) == 1 and first in _AGENT_HOME_FILES):
            return ("in an agent program's own settings (its hooks, permissions and MCP servers are there, and a "
                    "change can switch AgentKit's hooks off)")
        if len(parts) == 1 and first in _SHELL_START_FILES:
            return "a file every new shell or git command reads at its start"
        if parts[-1].lower().endswith("profile.ps1"):
            return "a PowerShell profile, which every new PowerShell runs at its start"
    norm_real = os.path.normcase(os.path.realpath(full)).rstrip(os.sep)
    for env_key in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw and os.path.isabs(raw):
            for other in (os.path.normcase(os.path.normpath(raw)).rstrip(os.sep),
                          os.path.normcase(os.path.realpath(raw)).rstrip(os.sep)):
                if any(cand == other or cand.startswith(other + os.sep) for cand in (norm, norm_real)):
                    return ("in an agent program's own settings (its hooks, permissions and MCP servers are there, "
                            "and a change can switch AgentKit's hooks off)")
    if os.sep == "/" and (norm.startswith("/etc/") or norm.startswith("/private/etc/")):
        return "a system file under /etc"
    return ""


# H-2 (6.2): a run of AgentKit setup from a shell line
_SETUP_WRAPPERS = frozenset(("python", "python3", "py", "sh", "bash", "zsh", "dash", "env", "call", "nohup", "timeout",
                             "sudo", "command", "exec", "cmd", "pwsh", "powershell", "&", "start", "time", "."))
_SETUP_NO_WRITE = frozenset(("--dry-run", "--diff", "--doctor", "--detect", "--list-agents", "--version", "--help",
                             "-h"))
_SETUP_KEEP = frozenset(("--yes", "-y", "--quiet", "--offline"))
_SETUP_KEEP_VALUE = ("--engine", "--project")
SETUP_RERUN = "a re-run of AgentKit setup with the saved answers"


def setup_run_words(words):
    """What one command (its words, the program first) does when it runs AgentKit setup (AgentKit/agentkit,
    agentkit.cmd or ue_agentkit_setup.cmd, also behind python, sh, cmd /c and the like): "" when it is no setup run
    or one that writes nothing (--dry-run, --diff, --doctor, --detect, --list-agents, --version, --help);
    SETUP_RERUN for `--yes` with nothing that changes a setting; else a few words that name what the run does
    ("--no-hooks", "--uninstall", "no --yes"). Setup rewrites the hook lines, the roles' tool limits and the
    project's settings, so only the plain re-run is everyday work for an agent. An option the hook does not know
    (a shortened one too: setup takes --uninst for --uninstall) counts as one that changes something."""
    if not words:
        return ""
    i, n = 0, len(words)
    while i < n:
        w = words[i].strip("\"'")
        name = _program_name(w)
        if name in _SETUP_WRAPPERS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w) or \
                (i and (w.startswith("-") or re.match(r"^(?:/[A-Za-z]|\d+[smh]?)$", w))):
            # python's -X utf8 and -W error take a value
            i += 2 if (i and w in ("-X", "-W")) else 1
            continue
        break
    if i >= n:
        return ""
    name = _program_name(words[i].strip("\"'"))
    if not (name == "agentkit" or name.startswith("ue_agentkit_setup")):
        return ""
    flags, j = [], i + 1
    while j < n:
        w = words[j].strip("\"'")
        if w.startswith("-"):
            low = w.lower().split("=", 1)[0]
            if low in _SETUP_KEEP_VALUE:
                j += 1 if "=" in w else 2
                continue
            flags.append(low)
        j += 1
    if any(f in _SETUP_NO_WRITE for f in flags):
        return ""
    other = [f for f in flags if f not in _SETUP_KEEP]
    if other:
        return ", ".join(other[:4])
    if not any(f in ("--yes", "-y") for f in flags):
        return "no --yes (setup then asks its questions, which only the human answers)"
    return SETUP_RERUN


KIT_LOCAL_FILES = ("touched.jsonl", "hooks.log", "hooks.log.1", "machine.json", "session.json", "handoff.md",
                   "results.json",     # 7.1: the last build and test result, for `uak status`
                   "uak-errors.jsonl", "kit-feedback.md", "kit-report.json", "kit-problems.json",
                   "impact-cache.json.gz",
                   # 6.2: the Python every launcher starts, the hooks' own among them: a wrong line there and no
                   # hook says anything any more
                   "python.txt",
                   # 6.3: the overlay's activity log and the window's own settings
                   "activity.jsonl", "overlay.json", "overlay.lock", "overlay-python.txt",
                   "changes.jsonl", "changes.1.jsonl",     # 9.8: what each edit changed, for the overlay
                   # 7.8: the last report and planned report (`uak report`), for the overlay; until 7.7 the
                   # touched-list.json and planned-list.json `uak hook` copied from the chat
                   "report.json", "planned-report.json", "touched-list.json", "planned-list.json",
                    # 9.9-10.46: subagent role attribution & state, unreadable-patch bounce counter, rules-diff marker,
                    # last-test pass record (`uak test --last`), and shell-to-session attribution map
                    "subagent-names.jsonl", "subagents.json", "subagents.lock", "patch-bounces.json",
                    "rules-diff.json", "last-test.json", "shell-sessions.json",
                    "session.lock", "handoff.lock", "problems.lock")
# 6.8: the program's compiled form, kept by AgentKit/tools/uak.py (uak_start.py) as uak-code-<python>.bin: whoever
# writes it decides what every hook does, like python.txt
KIT_CODE_PREFIX = "uak-code-"
# 6.8: the folder of the overlay's history, AgentKit/.local/history/ (the activity log's older parts)
KIT_HISTORY_DIR = "history"


def _who(call):
    """Who made the call for the touched-files log: the host's agent name, else "subagent"/"director" when the host
    marks subagent calls, else "unknown" (Cursor and Gemini do not say)."""
    if call.who:
        return call.who
    if call.subagent:
        return "subagent"
    return "director" if call.knows_subagent else "unknown"


# 10.2: the owner's own say over the checks. Each stock rule of the hook has a switch file of its own,
# AgentKit/custom/hooks/<name>.json ({"on": true}); the rule's name is the file's name. A missing or unreadable file
# means on. The owner's own lists are in AgentKit/custom/hooks.json. Agents change neither (a wall without a switch).
# 10.3: the files alone are not the last word. The app (or `uak rules --accept`, in the human's own terminal) keeps
# the ACCEPTED copy of a project's rules outside the project (SEAL_DIR in the app's folder). While both are there the
# stricter of the two holds: a check is off only when the file AND the accepted copy say so, a list entry holds when
# EITHER names it. So whatever changes the files without the human (an agent's command the hook could not read, a
# project-wide replace, a branch switch) can make the rules stricter and never looser.
HOOK_RULES_DIR = "hooks"
HOOK_RULE_IDS = ("binary-assets", "delete-project-files", "bulk-delete", "version-control", "engine-files",
                 "build-and-saved-folders", "outside-project", "project-settings-files", "mcp-servers",
                 "agent-hook-settings", "kit-files", "snapshots", "unreadable-changes", "strict-delegation",
                 "role-limits")
# the ones a warning goes with when they are off (the app's Project rules page and `uak doctor` say why)
HOOK_RULES_KEEP = frozenset(("binary-assets", "delete-project-files", "bulk-delete", "version-control",
                             "engine-files", "agent-hook-settings", "kit-files", "snapshots", "unreadable-changes"))
CUSTOM_RULES_FILE = "hooks.json"
CUSTOM_RULE_LISTS = ("never_touch", "ask_first", "never_run", "ask_before_run")
CUSTOM_RULE_LABELS = {"never_touch": "never touch", "ask_first": "ask first", "never_run": "never run",
                      "ask_before_run": "ask before running"}
CUSTOM_RULES_MAX = 2000         # entries read per list (10.2 read 200 and passed over the rest without a word)
SEAL_DIR = "rules"              # in the app's folder (app_home): the accepted copy of each project's rules
SEAL_VERSION = 1
HOLDS_BUDGET = 1.0              # seconds a delete of a folder may take to be looked through for a *.ext entry
HOLDS_MAX = 200000              # ... and names looked at
_OFF_WORDS = frozenset(("off", "no", "false", "0"))


def hook_rule_name(rule_id):
    """The rule's name as people read it, from its file name: binary-assets -> "Binary assets"."""
    text = str(rule_id).replace("-", " ").replace("_", " ").strip()
    text = " ".join("MCP" if w.lower() == "mcp" else w for w in text.split())      # (the one short form in a name)
    return text[:1].upper() + text[1:]


def hook_rules_dir(project):
    p = os.path.join(project.agentkit_dir, "custom", HOOK_RULES_DIR)
    main_dir = getattr(project, "main_dir", project.dir)
    if not os.path.isdir(p) and main_dir != project.dir:
        alt = os.path.join(main_dir, "AgentKit", "custom", HOOK_RULES_DIR)
        if os.path.isdir(alt):
            return alt
    return p


def _rule_json(path):
    """A rule file's JSON as people save it (10.3): UTF-8 with or without a mark, UTF-16 (what Windows PowerShell's
    `>` and Set-Content write), // and /* */ comments, a comma after the last entry. Raises OSError or ValueError;
    a file nested too deep to read is a ValueError too, never a crash of the hook."""
    try:
        return loads_json_lenient(read_text(path))
    except RecursionError:
        raise ValueError("it is nested too deep to read")


def _read_rule_states_dir(folder):
    """({rule id: on}, [problems]) from one AgentKit/custom/hooks folder."""
    states, problems = {}, []
    by_rule = {}
    listed = False
    try:
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(".json"):
                by_rule.setdefault(name[:-5].lower(), []).append(name)
        listed = True
    except (OSError, IOError):
        pass
    for rule in HOOK_RULE_IDS:
        states[rule] = True
        matches = by_rule.get(rule) or []
        if len(matches) > 1:
            problems.append("AgentKit/custom/%s has more than one file for %s (%s): the rule stays on" % (
                HOOK_RULES_DIR, rule, ", ".join(matches)))
            continue
        if len(matches) == 1:
            full = os.path.join(folder, matches[0])
            shown = matches[0]
        elif not listed:
            full = os.path.join(folder, rule + ".json")
            shown = rule + ".json"
            if not os.path.isfile(full):
                continue
        else:
            continue
        try:
            doc = _rule_json(full)
        except (OSError, IOError, ValueError) as exc:
            problems.append("AgentKit/custom/%s/%s cannot be read (%s): the rule stays on" % (
                HOOK_RULES_DIR, shown, str(exc)[:80]))
            continue
        value = doc.get("on") if isinstance(doc, dict) else None
        if value is False or (isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0) or \
                (isinstance(value, str) and value.strip().lower() in _OFF_WORDS):
            states[rule] = False
        elif value is not True and not (isinstance(value, str) and value.strip().lower() in ("on", "yes", "true")):
            problems.append('AgentKit/custom/%s/%s has no "on": true or "on": false: the rule stays on' % (
                HOOK_RULES_DIR, shown))
    for key in sorted(by_rule):
        if key not in HOOK_RULE_IDS:
            for name in by_rule[key]:
                problems.append("AgentKit/custom/%s/%s is not a rule this AgentKit knows: it does nothing" % (
                    HOOK_RULES_DIR, name))
    return states, problems


def hook_rule_states(project):
    """({rule id: on}, [problems]) from the switch FILES. Off only when a readable file says so ("on": false);
    anything else (no file, a file that is not JSON, no "on", or ambiguous case-variant files) leaves the rule on.
    In a linked git worktree, reads both main_dir and worktree switch folders (strictest wins: on if either is on).
    What counts for the hook is effective_rules (the files and the accepted copy together)."""
    folder = hook_rules_dir(project)
    states, problems = _read_rule_states_dir(folder)
    main_dir = getattr(project, "main_dir", project.dir)
    if main_dir != project.dir:
        main_folder = os.path.join(main_dir, "AgentKit", "custom", HOOK_RULES_DIR)
        if os.path.isdir(main_folder) and os.path.normcase(os.path.realpath(main_folder)) != \
                os.path.normcase(os.path.realpath(folder)):
            m_states, m_problems = _read_rule_states_dir(main_folder)
            for rule in HOOK_RULE_IDS:
                states[rule] = bool(states.get(rule, True) or m_states.get(rule, True))
            for prob in m_problems:
                if prob not in problems:
                    problems.append(prob)
    return states, problems


def custom_rules_path(project):
    p = os.path.join(project.agentkit_dir, "custom", CUSTOM_RULES_FILE)
    main_dir = getattr(project, "main_dir", project.dir)
    if not os.path.isfile(p) and main_dir != project.dir:
        alt = os.path.join(main_dir, "AgentKit", "custom", CUSTOM_RULES_FILE)
        if os.path.isfile(alt):
            return alt
    return p


def _custom_lists(doc, where, problems):
    """{list: [entries]} from a parsed hooks.json (or the accepted copy's "lists"). 10.3: a list's name is read
    without its letter case and with - or a blank for _ ("Never-Touch"), and one line of text stands for a list of
    one, so a slip in a hand-edited file drops nothing without a word."""
    out = dict((key, []) for key in CUSTOM_RULE_LISTS)
    if not isinstance(doc, dict):
        return out
    seen = set()
    for raw, value in doc.items():
        key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
        if key not in CUSTOM_RULE_LISTS:
            if not str(raw).startswith("_"):
                problems.append('%s: "%s" is not a list AgentKit knows: it does nothing' % (where, str(raw)[:40]))
            continue
        if value is None:
            continue
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            problems.append('%s: "%s" is not a list: left out' % (where, raw))
            continue
        if key in seen:
            problems.append('%s: "%s" is there twice: both are read' % (where, key))
        seen.add(key)
        for item in value[:CUSTOM_RULES_MAX]:
            text = item.strip() if isinstance(item, str) else ""
            if not text or len(text) > 300 or "\n" in text:
                problems.append('%s: an entry of "%s" is not a line of text: left out' % (where, key))
            elif text not in out[key]:
                out[key].append(text)
        if len(value) > CUSTOM_RULES_MAX:
            problems.append('%s: "%s" has more than %d entries: the rest is NOT in force' % (
                where, key, CUSTOM_RULES_MAX))
    return out


def _read_custom_rules_file(full, where):
    out = dict((key, []) for key in CUSTOM_RULE_LISTS)
    problems = []
    if not os.path.isfile(full):
        return out, problems, ""
    try:
        doc = _rule_json(full)
    except (OSError, IOError, ValueError) as exc:
        why = str(exc)[:80]
        return out, ["%s cannot be read (%s)" % (where, why)], why
    if not isinstance(doc, dict):
        return out, ["%s is not a JSON object" % where], "it is not a JSON object"
    return _custom_lists(doc, where, problems), problems, ""


def custom_rules(project):
    """({list name: [entries]}, [problems], why the file cannot be read or "") from AgentKit/custom/hooks.json: the
    owner's own never-touch and ask-first paths and never-run and ask-before-run commands. In a linked git worktree,
    merges main_dir's hooks.json with the worktree's copy (strict union) so newly added main-repo rules always hold."""
    where = "AgentKit/custom/%s" % CUSTOM_RULES_FILE
    full = custom_rules_path(project)
    out, problems, unreadable = _read_custom_rules_file(full, where)
    main_dir = getattr(project, "main_dir", project.dir)
    if main_dir != project.dir:
        main_full = os.path.join(main_dir, "AgentKit", "custom", CUSTOM_RULES_FILE)
        if os.path.isfile(main_full) and os.path.normcase(os.path.realpath(main_full)) != \
                os.path.normcase(os.path.realpath(full)):
            m_out, m_problems, m_unreadable = _read_custom_rules_file(main_full, where)
            for key in CUSTOM_RULE_LISTS:
                for entry in m_out[key]:
                    if entry not in out[key]:
                        out[key].append(entry)
            for prob in m_problems:
                if prob not in problems:
                    problems.append(prob)
            if m_unreadable and not unreadable:
                unreadable = m_unreadable
    return out, problems, unreadable


# ---- 10.3: the accepted copy of a project's rules, outside the project ----------------------------------------------
def seal_dir():
    return os.path.join(app_home(), SEAL_DIR)


def seal_path(project_dir):
    """The accepted copy's file for a project folder (the same name src/agentkit/hookrules.py works out)."""
    full = os.path.normcase(os.path.realpath(project_dir))
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(full))[:40] or "project"
    tag = hashlib.sha256(full.encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return os.path.join(seal_dir(), "%s-%s.json" % (name, tag))


def read_seal(project):
    """(the accepted copy {"off": set of rule ids, "lists": {...}} or None when there is none, problem). A copy that
    is there and cannot be read counts as "everything on, no list of its own" and is named as a problem."""
    base = getattr(project, "main_dir", project.dir)
    full = seal_path(base)
    if not os.path.isfile(full) and base != project.dir:
        full = seal_path(project.dir)
    if not os.path.isfile(full):
        return None, ""
    try:
        doc = _rule_json(full)
        if not isinstance(doc, dict):
            raise ValueError("it is not a JSON object")
    except (OSError, IOError, ValueError) as exc:
        return {"off": set(), "lists": dict((k, []) for k in CUSTOM_RULE_LISTS)}, (
            "the accepted copy of this project's rules (%s) cannot be read (%s): every check counts as on until "
            "the rules are accepted again" % (full, str(exc)[:80]))
    off = doc.get("off") if isinstance(doc.get("off"), list) else []
    return {"off": set(str(x) for x in off if isinstance(x, str)),
            "lists": _custom_lists(doc.get("lists") if isinstance(doc.get("lists"), dict) else {}, "", [])}, ""


def write_seal(project, states, lists):
    """Keep `states` ({rule: on}) and `lists` as the accepted copy (`uak rules --accept`; the app writes the same
    file through hookrules.py)."""
    base = getattr(project, "main_dir", project.dir)
    full = seal_path(base)
    ensure_dir(os.path.dirname(full))
    write_json_atomic(full, {"v": SEAL_VERSION, "project": base, "t": iso_now(),
                             "off": sorted(r for r in HOOK_RULE_IDS if not states.get(r, True)),
                             "lists": dict((k, list(lists.get(k) or [])) for k in CUSTOM_RULE_LISTS)})
    return full


def effective_rules(project):
    """What the hook goes by: {"states": {rule: on}, "lists": {...}, "problems": [...], "sealed": an accepted copy is
    there, "diff": [what the files say that the accepted copy does not, in words], "ignored_off": [rules the files
    switch off without the human's accept: they stay on], "unreadable": why hooks.json cannot be read ("" when it
    can, or when the accepted copy stands in for it)}."""
    file_states, problems = hook_rule_states(project)
    file_lists, more, unreadable = custom_rules(project)
    problems = problems + more
    seal, seal_problem = read_seal(project)
    out = {"states": dict(file_states), "lists": file_lists, "problems": problems, "sealed": seal is not None,
           "diff": [], "ignored_off": [], "unreadable": unreadable, "file_unreadable": unreadable,
           "file_states": file_states, "file_lists": file_lists}
    if seal is None:
        return out
    if seal_problem:
        problems.append(seal_problem)
    diff = out["diff"]
    for rule in HOOK_RULE_IDS:
        file_off, seal_off = not file_states.get(rule, True), rule in seal["off"]
        out["states"][rule] = not (file_off and seal_off)
        if file_off and not seal_off:
            out["ignored_off"].append(rule)
            diff.append("%s is switched off in its file but not in the accepted copy: it stays ON" %
                        hook_rule_name(rule))
        elif seal_off and not file_off:
            diff.append("%s is switched on in its file (the accepted copy has it off): it is ON" %
                        hook_rule_name(rule))
    lists = {}
    for key in CUSTOM_RULE_LISTS:
        theirs = seal["lists"].get(key) or []
        mine = [] if unreadable else file_lists[key]
        lists[key] = theirs + [x for x in mine if x not in theirs]
        if unreadable:
            continue
        for entry in theirs:
            if entry not in mine:
                diff.append("`%s` is gone from the %s list in the file: it still HOLDS" % (
                    entry, CUSTOM_RULE_LABELS[key]))
        for entry in mine:
            if entry not in theirs:
                diff.append("`%s` is new on the %s list in the file: it holds" % (entry, CUSTOM_RULE_LABELS[key]))
    if unreadable:
        diff.append("AgentKit/custom/%s cannot be read: the accepted copy's lists hold" % CUSTOM_RULES_FILE)
        out["unreadable"] = ""
    out["lists"] = lists
    return out


# ---- the owner's own paths --------------------------------------------------------------------------------------------
def _wild_rx(pattern):
    """A path entry with * (any letters) and ? (one letter) as a pattern. 10.3: [ and ] are letters of the name (a
    folder called [WIP]), as an owner means them; 10.2 read them as a set of letters and the entry fitted nothing."""
    return re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern) + r"\Z",
                      re.S)


def custom_path_pattern(text):
    """An entry of never_touch / ask_first as the forms it stands for, each (pattern, wild, absolute, rx, rx below):
    lower case, / between the parts, no ./ at the start, no / or /. at the end, no doubled /. 10.3: what an owner
    types and 10.2 never matched: /Game/Core is Content/Core; an entry with a / in front (/Content/Core) is read
    both as a path from the project folder and as a path from the drive's root; ~ is the home folder."""
    p = str(text).strip().strip("\"'").replace("\\", "/")
    if p.startswith("~"):
        p = os.path.expanduser(p).replace("\\", "/")
    unc = p.startswith("//")
    p = re.sub(r"/{2,}", "/", p).lower()
    if unc:
        p = "/" + p
    while p.startswith("./"):
        p = p[2:]
    while p.endswith("/."):
        p = p[:-2]
    if re.match(r"^[a-z]:$", p):
        p += "/"
    if len(p) > 1 and not re.match(r"^[a-z]:/$", p):
        p = p.rstrip("/") or "/"
    wild = bool(re.search(r"[*?]", p))
    forms = []
    if re.match(r"^/game(?:/|$)", p):
        forms.append(("content" + p[5:], False))
    elif re.match(r"^[a-z]:/", p) or unc:
        forms.append((p, True))
    elif p.startswith("/"):
        forms.append((p, True))
        if p.strip("/"):
            forms.append((p.strip("/"), False))
    else:
        forms.append((p, False))
    return [(q, wild, absolute, _wild_rx(q) if wild else None, _wild_rx(q + "/*") if wild else None)
            for q, absolute in forms if q]


def custom_path_fits(pattern, rel, full):
    """True when the path (rel: from the project folder, full: absolute; both lower case with /) is what the entry
    names: the file or folder itself, anything inside the folder, or a name the wildcard fits."""
    p, wild, absolute, rx, below = pattern
    path = full if absolute else rel
    if not wild:
        return path == p or path == p.rstrip("/") or path.startswith(p if p.endswith("/") else p + "/")
    if "/" not in p:
        return any(rx.match(part) for part in path.split("/"))
    return bool(rx.match(path) or below.match(path))


def custom_path_holds(pattern, rel, full, disk):
    """Whether the folder (rel / full as in custom_path_fits; disk: its real path) holds something the entry names
    (deleting or moving the folder takes that along): True, False, or None when the hook could not look through all
    of it in time. A wildcard without a folder (*.pem) is looked for on disk. 10.3: 10.2 stopped at 4000 names and
    then said "it holds one", so no large folder could be deleted any more (rm -rf Intermediate) and the reason was
    false; now the whole folder is read, and past HOLDS_BUDGET the answer is "not known" (a question, not a refusal)."""
    p, wild, absolute, rx, below = pattern
    path = full if absolute else rel
    if not wild:
        return p.startswith(path.rstrip("/") + "/") or (path in ("", ".") and not absolute)
    if "/" in p:
        stem = re.split(r"[*?]", p)[0]
        prefix = path.rstrip("/") + "/"
        if stem.startswith(prefix) or (path in ("", ".") and not absolute):
            return True
        if stem and not prefix.startswith(stem):
            return False
        # The wildcard spans into `path` (e.g. Source/*/Secret.h when deleting Source/MyModule): check entries on disk
        if not os.path.isdir(disk):
            return False
        base = path.rstrip("/")
        seen, until = 0, time.time() + HOLDS_BUDGET
        try:
            for root, dirs, files in os.walk(disk):
                sub = os.path.relpath(root, disk).replace(os.sep, "/")
                sub = "" if sub == "." else sub
                for name in dirs + files:
                    child = "/".join(x for x in (base, sub, name) if x).lower()
                    if rx.match(child) or below.match(child):
                        return True
                seen += len(dirs) + len(files)
                if seen > HOLDS_MAX or time.time() > until:
                    return None
        except (OSError, IOError, ValueError):
            return None
        return False
    seen, until = 0, time.time() + HOLDS_BUDGET
    try:
        for _root, dirs, files in os.walk(disk):
            for name in dirs + files:
                if rx.match(name.lower()):
                    return True
            seen += len(dirs) + len(files)
            if seen > HOLDS_MAX or time.time() > until:
                return None
    except (OSError, IOError, ValueError):
        return None
    return False


# ---- the owner's own commands -----------------------------------------------------------------------------------------
def custom_command_entry(text):
    """An entry of never_run / ask_before_run, read as a command: its first word is the PROGRAM, the others are
    words the command must have. 10.3: 10.2 looked for the entry's words anywhere in the line's text, so `rm` also
    refused `cat rm.txt`, and `git reset --hard` a commit message that names it; and it wanted the words next to
    each other, so `git -C . reset --hard` passed. Now a command fits when the program it runs is the entry's first
    word and it has the entry's other words: plain words in the entry's order (other words may stand between),
    options anywhere (--hard; the letters of -rf also as -fr, -r -f or -rfv). * in a word stands for any letters;
    a word that is only * stands for anything, also nothing."""
    words = [w.strip("\"'") for w in str(text).split()]
    words = [w for w in words if w]
    if not words:
        return None
    entry = {"text": " ".join(str(text).split()), "program": _program_name(words[0]), "plain": [], "long": [],
             "short": set(), "rx": None}
    for w in words[1:]:
        low = w.lower()
        if low == "*":
            continue
        if re.match(r"^-[A-Za-z]{1,3}$", w):
            entry["short"].update(w[1:])
        elif low.startswith("-") or (low.startswith("/") and len(low) <= 3):
            entry["long"].append(low)
        else:
            entry["plain"].append(_wild_rx(low))
    # the 10.2 way, kept for a line the hook cannot split into commands
    parts = []
    for i, word in enumerate(words):
        body = r"\S*".join(re.escape(x) for x in word.split("*"))
        parts.append("[\"']?" + body + (r"(?:\.(?:exe|cmd|bat|sh|py))?" if i == 0 else "") + "[\"']?")
    try:
        entry["rx"] = re.compile(r"(?<![\w./\\-])" + r"\s+".join(parts) + r"(?![\w.-])", re.I)
        entry["program_rx"] = _wild_rx(entry["program"])
    except re.error:
        return None
    return entry


def custom_command_fits(entry, words):
    """True when the command `words` (the program first, quotes removed, what stands before a command left out) is
    what the entry names."""
    if not words or not entry["program_rx"].match(_program_name(words[0])):
        return False
    raw_args = list(words[1:])
    # Expand attached short-flag values like `-XPOST` into `-X`, `POST` when `-X` is one of the entry's short flags.
    expanded_raw = []
    for a in raw_args:
        if entry["short"] and len(a) >= 3 and a.startswith("-") and not a.startswith("--") and a[1] in entry["short"] \
                and any(rx.match(a[2:].lower()) for rx in entry["plain"]):
            expanded_raw.append("-" + a[1])
            expanded_raw.append(a[2:])
        else:
            expanded_raw.append(a)
    args = [w.lower() for w in expanded_raw]
    at = 0
    for rx in entry["plain"]:
        while at < len(args) and not rx.match(args[at]):
            at += 1
        if at >= len(args):
            return False
        at += 1
    for flag in entry["long"]:
        if not any(a == flag or a.startswith(flag + "=") or a.startswith(flag + ":") for a in args):
            return False
    if entry["short"]:
        have = set()
        for a in expanded_raw:
            if re.match(r"^-[A-Za-z]+$", a):
                have.update(a[1:])
        if not entry["short"] <= have:
            return False
    return True


def commands_run(words):
    """The commands inside one command's words: the command itself, and what find runs for each file (-exec, -ok)."""
    out = [words]
    for i, w in enumerate(words[:-1]):
        if w in ("-exec", "-execdir", "-ok", "-okdir"):
            out.append(_command_words(words[i + 1:]))
    return out


# programs whose output is a list of NAMES (what a pipe then hands to xargs, a loop or ForEach-Object)
_NAME_LISTERS = frozenset(("find", "ls", "dir", "get-childitem", "gci", "echo", "printf", "write-output", "fd",
                           "locate", "tree", "where", "git", "rg", "grep", "egrep", "fgrep", "findstr", "p4",
                           "select-string", "sls", "resolve-path", "get-item", "gi", "realpath", "readlink",
                           "basename", "dirname"))
# programs that make a second name for a file or folder: a link to a protected place is a second door into it
_LINK_MAKERS = frozenset(("ln", "mklink", "junction", "fsutil", "new-item", "ni", "link"))
_INDEX_ONLY_GIT = frozenset(("add", "commit", "stage"))        # they record what is on disk and change no file
# programs that run the script named by their first plain word (that word is what RUNS, not a file worked on)
_SCRIPT_RUNNERS = frozenset(("sh", "bash", "zsh", "dash", "ksh", "python", "python3", "py", "pythonw", "pwsh",
                             "powershell", "cmd", "node", "call", "start", "source", ".", "start-process", "saps",
                             "invoke-command", "icm", "watch", "time", "nice", "nohup", "env", "command", "exec",
                             "wsl", "npx", "uv", "poetry", "flock", "strace", "ionice", "chronic", "caffeinate"))
_PERMISSION_PROGRAMS = ("chmod", "chown", "chgrp", "attrib", "icacls", "cacls")
_ASSIGN_SEGMENT_RX = _rx(r"^\s*(?:(?:export|set|local|declare|readonly|typeset|setx)\s+)?\$?(?:env:)?[A-Za-z_]\w*\s*=")
# programs the read-only list does not know (its answer is "ask") that are known to CHANGE the files they name
_CHANGERS = frozenset(("unzip", "gunzip", "bunzip2", "unxz", "gzip", "bzip2", "xz", "zstd", "chmod", "chown", "chgrp",
                       "attrib", "icacls", "cacls", "takeown", "shred", "truncate", "dd", "patch", "rsync", "robocopy",
                       "xcopy", "ln", "mklink", "install", "perl", "ruby", "expand-archive", "set-acl",
                       "set-itemproperty", "clear-content", "rename-item", "ren", "rename"))
_ARCHIVE_PACKERS = frozenset(("zip", "7z", "7za", "compress-archive"))     # they read what they name
_RULES_TEXT_RX = _rx(r"custom[\\/]+hooks(?![\w-])", re.I)
_RULES_ACCEPT_RX = _rx(_BIN + r"(?:uak(?:_main|_start)?|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}\s+rules\b[^;&|]{0,1000}?\s"
                              r"--(?:accept|seal)\b", re.I)
_CODE_STRING_RX = _rx(r"[rRbBuU]{0,2}(?:'([^'\n]{1,400})'|\"([^\"\n]{1,400})\")")
_CONTENT_PATH_RX = _rx(r"(?<![\w.:/-])/([A-Za-z][A-Za-z0-9_]{0,63})((?:/[A-Za-z0-9_\-. ]{1,128})*)")
_ENGINE_MOUNTS = frozenset(("engine", "script", "temp", "memory", "extra", "config", "enginedata", "niagara",
                            "paper2d", "usr", "bin", "tmp", "etc", "home", "var", "opt", "dev", "proc", "mnt"))
_GOING_WORDS_RX = _rx(r"delet|remov|renam|move|destroy|unlink|rmtree|rmdir|obliterat|purge|wipe", re.I)
# options whose value is a pattern for what to leave out or to look for, not a place the command works on
# (grep --exclude-dir=AgentKit, Get-ChildItem -Exclude AgentKit, find -not -path './AgentKit/*', rg -g '!AgentKit/**')
_PATTERN_OPTION_RX = _rx(r"^--?(?:exclude|include|ignore|glob|filter|name|iname|path|ipath|wholename|iwholename|"
                         r"regex|iregex|not|prune|g|x|pattern|regexp)(?:-[a-z-]+)?$", re.I)
_EXCLUDE_OPTION_RX = _rx(r"^--?(?:exclude|ignore|not|prune|x)(?:-[a-z-]+)?$", re.I)
_SCRIPT_WORD_RX = _rx(r"[\\/]|\.(?:py|pyw|sh|bash|cmd|bat|ps1|js|mjs|cjs|rb|pl)$", re.I)


def _is_powershell_call(call):
    if call.tool.lower() == "powershell" or getattr(call, "human_ok_ps", False):
        return True
    if call.agent == "codex":
        cmd = call.command or ""
        if IS_WINDOWS or _PS_WRITE_METHOD_RX.search(_unquoted(cmd, True)) or \
                re.search(r"(?:^|[;&|]\s*)(?:pwsh|powershell)(?:\.exe)?\b", cmd, re.I):
            return True
    return False


class HookPolicy(object):
    """Decides allow / ask / deny for a normalized call from the agent-safety rule and the project's answers.
    Edit tools and shell write targets go through the same classify_path, so no wall depends on which tool
    touched the file. Precedence: deny before ask before allow, over every path and rule that applies."""

    def __init__(self, project, light=False):
        self.p = project
        self._project_real = os.path.realpath(project.dir)
        self.project_dir = os.path.normcase(self._project_real)
        root = "" if light else project.engine_root_hint()
        self.engine_root = os.path.normcase(os.path.realpath(root)) if root else ""
        self.autonomy = str(cfg_get(project.config, "autonomy") or "balanced").lower()
        self.delegation = str(cfg_get(project.config, "delegation") or "flexible").lower()
        sa = str(cfg_get(project.config, "spawn_agents") or "ask").strip().lower()
        self.spawn_agents = sa if sa in ("never", "ask", "always") else "ask"
        self.specialist_roles = frozenset() if light else self._load_specialist_roles(project)
        ws = cfg_get(project.config, "workspace") or "."
        self.workspace = os.path.normcase(os.path.realpath(os.path.join(project.dir, str(ws))))
        self.vcs_kind = "" if light else project_vcs_kind(project)
        self._wt_cache = {}
        self.main_repo_root = self._find_git_root(getattr(project, "main_dir", project.dir))
        self._editor_servers = None
        self._editor_ports = set()
        self._user_servers = None
        self._own_dirs = ()         # the calling agent's own data folders (own_data_dirs), set per call in decide()
        self._whole = self._kit_all = None
        # 10.2: the owner's switches (one per stock rule) and the owner's own lists. 10.3: as effective_rules gives
        # them (the files and the accepted copy together, the stricter of the two)
        self.rules = effective_rules(project)
        self.switches = self.rules["states"]
        if light:
            self.never_touch = self.ask_first = self.never_run = self.ask_before_run = []
        else:
            mine = self.rules["lists"]
            self.never_touch = [(t, f) for t in mine["never_touch"] for f in custom_path_pattern(t)]
            self.ask_first = [(t, f) for t in mine["ask_first"] for f in custom_path_pattern(t)]
            self.never_run = [e for e in (custom_command_entry(t) for t in mine["never_run"]) if e]
            self.ask_before_run = [e for e in (custom_command_entry(t) for t in mine["ask_before_run"]) if e]
        self._glob_budget = [24, time.time() + 0.4]     # wildcards looked up on disk per call, and until when
        self.rules_dir = os.path.normcase(os.path.realpath(hook_rules_dir(project)))
        self.rules_file = os.path.normcase(os.path.realpath(custom_rules_path(project)))
        self._main_dir_real = os.path.realpath(getattr(project, "main_dir", project.dir))
        self.main_dir = os.path.normcase(self._main_dir_real)
        self._all_rules_dirs = (self.rules_dir,)
        self._all_rules_files = (self.rules_file,)
        if self.main_dir != self.project_dir:
            m_rdir = os.path.normcase(os.path.realpath(os.path.join(self._main_dir_real, "AgentKit", "custom", HOOK_RULES_DIR)))
            m_rfile = os.path.normcase(os.path.realpath(os.path.join(self._main_dir_real, "AgentKit", "custom", CUSTOM_RULES_FILE)))
            p_rdir = os.path.normcase(os.path.realpath(os.path.join(self._project_real, "AgentKit", "custom", HOOK_RULES_DIR)))
            p_rfile = os.path.normcase(os.path.realpath(os.path.join(self._project_real, "AgentKit", "custom", CUSTOM_RULES_FILE)))
            self._all_rules_dirs = tuple(dict.fromkeys((self.rules_dir, p_rdir, m_rdir)))
            self._all_rules_files = tuple(dict.fromkeys((self.rules_file, p_rfile, m_rfile)))
        try:
            self.app_dir = os.path.normcase(os.path.realpath(app_home()))
        except (OSError, ValueError):
            self.app_dir = ""
        if not self.on("strict-delegation"):
            self.delegation = "flexible"

    @staticmethod
    def _load_specialist_roles(project):
        """Installed uak-<id> specialist names (lowercase) from project.json roles.specialists, falling back to
        AgentKit/roles/*.md (excluding director). Empty set when neither exists (old/minimal test fixtures)."""
        listed = cfg_get(project.config, "roles.specialists")
        if isinstance(listed, list) and listed:
            out = set()
            for r in listed:
                s = str(r or "").strip().lower()
                if s and s != "director":
                    out.add(s if s.startswith(SPECIALIST_PREFIX) else SPECIALIST_PREFIX + s)
            if out:
                return frozenset(out)
        rdir = os.path.join(project.agentkit_dir, "roles")
        if not os.path.isdir(rdir) and getattr(project, "main_dir", project.dir) != project.dir:
            rdir = os.path.join(project.main_dir, "AgentKit", "roles")
        out = set()
        try:
            for name in os.listdir(rdir):
                if name.lower().endswith(".md"):
                    rid = name[:-3].strip().lower()
                    if rid and rid != "director":
                        out.add(rid if rid.startswith(SPECIALIST_PREFIX) else SPECIALIST_PREFIX + rid)
        except (OSError, IOError):
            pass
        return frozenset(out)

    @staticmethod
    def _find_git_root(folder):
        try:
            cur = os.path.realpath(os.path.abspath(folder))
        except OSError:
            return ""
        for _ in range(40):
            if os.path.isdir(os.path.join(cur, ".git")):
                return os.path.normcase(cur)
            parent = os.path.dirname(cur)
            if parent == cur:
                return ""
            cur = parent
        return ""

    def is_installed_specialist(self, name):
        """True when `name` is an installed AgentKit specialist (`uak-*` in roles.specialists / AgentKit/roles/)."""
        low = str(name or "").strip().lower()
        if not low or not low.startswith(SPECIALIST_PREFIX):
            return False
        if self.specialist_roles:
            return low in self.specialist_roles
        return True

    def on(self, rule):
        """True unless the owner switched this stock rule off (AgentKit/custom/hooks/<rule>.json, and accepted)."""
        return self.switches.get(rule, True)

    # -- 10.2: the owner's own rules ---------------------------------------------------------------------------------
    def is_rules_path(self, full):
        """True for the files the wall stands round: a switch file (or the folder of them), the owner's lists, and
        the app's own folder, where the accepted copy of the rules is kept."""
        norm = os.path.normcase(os.path.normpath(full))
        return norm in self._all_rules_files or any(self._under(norm, d) for d in self._all_rules_dirs) or \
            bool(self.app_dir and self._under(norm, self.app_dir))

    def hooks_stand_on(self, full):
        """"" or what `full` is, for the files the hooks themselves stand on: AgentKit's own program (every hook
        runs from AgentKit/tools/), the Python it starts with, subagent role records, and the agent programs' hook
        settings. 10.3: an edit tool or a command the hook can read never got at them; one line it could NOT read did
        (`python -c "open('AgentKit/tools/uak_main.py', 'w')"` leaves a hook that checks nothing), and that makes
        every other wall worth nothing. Each under the switch of its stock rule (Kit files, Agent hook settings)."""
        inside = self._under(full, self.project_dir)
        in_main = self.main_dir != self.project_dir and self._under(full, self.main_dir)
        rel_for_check = None
        if inside:
            rel_for_check = self.rel(full)
        elif in_main:
            try:
                rel_for_check = os.path.relpath(full, self._main_dir_real).replace(os.sep, "/")
            except ValueError:
                rel_for_check = None
        if rel_for_check is not None:
            parts = [x.lower() for x in rel_for_check.split("/")]
            if parts[:2] == ["agentkit", ".local"] and len(parts) == 3 and parts[2] in (
                    "subagent-names.jsonl", "subagents.json", "subagents.lock"):
                return "AgentKit's subagent role record, which strict delegation and read-only walls depend on"
            if self.on("kit-files"):
                if parts[:2] == ["agentkit", "tools"]:
                    return "part of AgentKit's own program, which every hook runs from"
                if parts in (["agentkit", "agentkit"], ["agentkit", "agentkit.cmd"]) or (
                        len(parts) == 1 and parts[0].startswith("ue_agentkit_setup") and parts[0].endswith(".cmd")):
                    return "an AgentKit setup launcher that the human runs directly"
                if parts[:2] == ["agentkit", ".local"] and len(parts) == 3 and (
                        parts[2] == "python.txt" or parts[2].startswith(KIT_CODE_PREFIX) or
                        parts[2] in ("shell-sessions.json", "touched.jsonl", "activity.jsonl", "session.json",
                                     "changes.jsonl", "changes.1.jsonl")):
                    return "what AgentKit's hooks stand on"
        if self.on("agent-hook-settings"):
            hook_files = [x.lower() for x in HOOK_CONFIG_FILES]
            ws_rel = self.rel_ws(full)
            if (ws_rel is not None and ws_rel.lower() in hook_files) or (rel_for_check is not None and
                                                                         rel_for_check.lower() in hook_files):
                return "an agent program's hook and permission settings, written by AgentKit setup"
            if not inside and not self._under(full, self.workspace):
                guarded = outside_guarded(full)
                if guarded and "agent program" in guarded:
                    return guarded
        return ""

    def rules_guard(self, full, lower_parts, inside, changing_folder, shell):
        """The one wall without a switch: the switch files and the owner's own rules are the human's. (decision,
        reason) or None. changing_folder: the target is deleted or moved."""
        if self.app_dir and self._under(os.path.normcase(os.path.normpath(full)), self.app_dir):
            return "deny", ("%s is in the UE AgentKit app's own folder, where the app keeps its settings and the "
                            "copy of each project's rules that the human accepted: agents never change it." %
                            full.replace(os.sep, "/"))
        if not inside:
            if self.main_dir != self.project_dir and self._under(full, self.main_dir):
                try:
                    m_rel = os.path.relpath(full, self._main_dir_real).replace(os.sep, "/")
                except ValueError:
                    return None
                m_parts = [x.lower() for x in m_rel.split("/")]
                m_rel_low = "/".join(m_parts)
                if m_parts[:3] == ["agentkit", "custom", HOOK_RULES_DIR] or \
                        m_rel_low == "agentkit/custom/" + CUSTOM_RULES_FILE:
                    return "deny", ("%s holds the project's rules for agents (the switches of AgentKit's checks, or "
                                    "the human's own never-touch and never-run lists): agents never change it. The "
                                    "human changes it on the Project rules page of the UE AgentKit app." % m_rel)
                if m_rel_low in ("agentkit", "agentkit/custom") and changing_folder:
                    return "deny", ("%s holds the project's rules for agents (AgentKit/custom/hooks/, "
                                    "AgentKit/custom/%s): agents do not delete or move it." % (m_rel, CUSTOM_RULES_FILE))
            return None
        rel = "/".join(lower_parts)
        if lower_parts[:3] == ["agentkit", "custom", HOOK_RULES_DIR] or \
                rel == "agentkit/custom/" + CUSTOM_RULES_FILE:
            return "deny", ("%s holds the project's rules for agents (the switches of AgentKit's checks, or the "
                            "human's own never-touch and never-run lists): agents never change it. The human "
                            "changes it on the Project rules page of the UE AgentKit app." % self.rel(full))
        if rel in ("agentkit", "agentkit/custom") and changing_folder:
            return "deny", ("%s holds the project's rules for agents (AgentKit/custom/hooks/, AgentKit/custom/%s): "
                            "agents do not delete or move it." % (self.rel(full), CUSTOM_RULES_FILE))
        if rel in ("agentkit", "agentkit/custom") and shell:
            return "ask", ("%s as a whole is the target of this command, and it holds the project's rules for "
                           "agents (AgentKit/custom/hooks/, AgentKit/custom/%s): that needs the human's yes. To add "
                           "a note, a rule or a skill, name the file." % (self.rel(full), CUSTOM_RULES_FILE))
        return None

    _LIST_WORDS = (
        ("deny", "never-touch", "agents do not change, delete or move it"),
        ("ask", "ask-first", "a change there needs the human's yes"))

    def custom_path(self, full, changing_folder=False):
        """(decision, reason) from the owner's own lists for a write to, or a delete or move of, `full`; or None."""
        hit = self.custom_hit(full, changing_folder)
        if not hit:
            return None
        decision, text, how = hit
        name, words = [(n, w) for d, n, w in self._LIST_WORDS if d == decision][0]
        shown = self.rel(full)
        if how == "unknown":
            return "ask", ("%s is a folder with more files than AgentKit's hook can look through in time, so it "
                           "cannot tell whether it holds what this project's %s list names (`%s`): the human "
                           "decides whether it is deleted or moved. The human set this list on the Project rules "
                           "page of the UE AgentKit app (AgentKit/custom/%s)." % (shown, name, text,
                                                                                  CUSTOM_RULES_FILE))
        return decision, ("%s %s this project's %s list (`%s`): %s. The human set this on the Project rules page "
                          "of the UE AgentKit app (AgentKit/custom/%s)." % (
                              shown, "is on" if how == "fits" else "holds what is on", name, text, words,
                              CUSTOM_RULES_FILE))

    def custom_hit(self, full, changing_folder=False):
        """(decision, the entry as written, "fits" | "holds" | "unknown") for `full`, or None. The strongest first:
        a never-touch entry before an ask-first one; "unknown" (a folder too large to look through) only when
        nothing else fits."""
        if not self.never_touch and not self.ask_first:
            return None
        low = os.path.normcase(os.path.normpath(full)).replace(os.sep, "/").lower()
        inside = self._under(full, self.project_dir)
        rel = self.rel(full).lower() if inside else "\0"
        unknown = None
        for entries, decision in ((self.never_touch, "deny"), (self.ask_first, "ask")):
            for text, pattern in entries:
                if custom_path_fits(pattern, rel, low):
                    return decision, text, "fits"
            if not changing_folder or not os.path.isdir(full):
                continue
            for text, pattern in entries:
                holds = custom_path_holds(pattern, rel, low, full)
                if holds:
                    return decision, text, "holds"
                if holds is None and unknown is None:
                    unknown = (decision, text, "unknown")
        return unknown

    def owner_says(self, path, cwd, going=False):
        """(decision, reason) of the wall and the owner's lists for one path (no stock rule), or None."""
        full = self._abs(path, cwd)
        inside = self._under(full, self.project_dir)
        guard = self.rules_guard(full, [x.lower() for x in self.rel(full).split("/")], inside, going, False)
        if guard:
            return guard
        return self.custom_path(full, going)

    def custom_command(self, call):
        """(decision, reason) from the owner's never-run and ask-before-run lists for a shell call; or None. Also:
        agents never accept the rules themselves (`uak rules --accept` is the human's, in their own terminal)."""
        if call.kind != "shell" or not call.command:
            return None
        powershell = _is_powershell_call(call)
        texts = [call.command] + nested_commands(call.command, powershell=powershell)
        glued = re.sub(r"(?<=\S)[\\`^]\r?\n(?=\S)", "", call.command)
        if glued != call.command:
            texts += [glued] + nested_commands(glued, powershell=powershell)
        commands = []
        try:
            for t in texts:
                for words in line_commands(t, powershell):
                    commands.extend(commands_run(words))
        except (ValueError, IndexError, RecursionError):
            commands = []
        if any("rules-accept" in uak_guarded_commands(words) for words in commands) or \
                (not commands and any(_RULES_ACCEPT_RX.search(t) for t in texts)):
            return "deny", ("This command accepts the project's rules for agents as they are in the files now "
                            "(`uak rules --accept`). That is the human's step, in their own terminal or on the "
                            "Project rules page of the UE AgentKit app: agents never do it.")
        if not (self.never_run or self.ask_before_run):
            return None
        for entries, decision in ((self.never_run, "deny"), (self.ask_before_run, "ask")):
            for entry in entries:
                if any(custom_command_fits(entry, words) for words in commands) or \
                        (not commands and any(entry["rx"].search(t) for t in texts)):
                    if decision == "deny":
                        return "deny", ("This command runs `%s`, which is on this project's never-run list: agents "
                                        "do not run it. The human set this on the Project rules page of the UE "
                                        "AgentKit app (AgentKit/custom/%s). Say what you wanted to do and let the "
                                        "human run it." % (entry["text"], CUSTOM_RULES_FILE))
                    return "ask", ("This command runs `%s`, which is on this project's ask-before-running list: "
                                   "it needs the human's yes first. The human set this on the Project rules page "
                                   "of the UE AgentKit app (AgentKit/custom/%s)." % (entry["text"],
                                                                                    CUSTOM_RULES_FILE))
        return None

    # -- 10.3: what a call NAMES, where the hook's own reading of a command finds no write ------------------------------
    def _named_paths(self, segment, words, quoted, cwd):
        """The protected places one command names (absolute paths; a switch file, the owner's lists, the app's
        folder, AgentKit/ or AgentKit/custom/ as a whole, a never-touch or ask-first path): its words, the value of
        an option (of=FILE, --out=FILE), what a wildcard names on disk, and the texts in quotes inside a word of
        code (python -c "open('FILE', 'w')")."""
        found, seen = [], set()
        cands = []
        before = ""
        # the words that are what RUNS (the program; the script a shell or an interpreter is given; what find
        # -exec runs): `AgentKit/tools/uak backup FILE` and `python3 AgentKit/tools/uak.py ...` run the kit, they do
        # not work on it
        cmd = _command_words(words)
        offset = len(words) - len(cmd)
        runs = set([offset])
        if cmd and _plain_verb(cmd[0]) in _SCRIPT_RUNNERS:
            for i, w in enumerate(cmd[1:], 1):
                # the script: the first word that is no option and looks like a file's name (no code text, no value
                # of an option such as `-X utf8`)
                if not w.startswith("-") and not re.match(r"^/[A-Za-z?]{1,2}$", w) and \
                        not re.search(r"[\s()'\"=;]", w) and _SCRIPT_WORD_RX.search(w):
                    runs.add(offset + i)
                    break
        for i, w in enumerate(words[:-1]):
            if w in ("-exec", "-execdir", "-ok", "-okdir"):
                runs.add(i + 1)
        before2 = ""
        for index, (word, was_quoted) in enumerate(zip(words, list(quoted) + [False] * len(words))):
            two_back, option = before2, before
            before2, before = before, word
            if not word or len(word) > 1024:
                continue
            inline = "=" in word and _PATTERN_OPTION_RX.match(word.split("=", 1)[0])
            if _PATTERN_OPTION_RX.match(option) or inline:
                # a pattern: what to look for or to leave out, no place the command works on. One that leaves out
                # (--exclude-dir=AgentKit, -not -path X, -g '!X') names nothing; one that picks (find -path
                # './AgentKit/tools/*') counts for the wall and for what the hooks stand on, not for a folder as a
                # whole or the owner's lists
                value = word.split("=", 1)[1] if inline else word
                left_out = _EXCLUDE_OPTION_RX.match(word.split("=", 1)[0] if inline else option) or \
                    value.startswith("!") or (not inline and two_back in ("-not", "!"))
                if not left_out and "\n" not in value:
                    cands.append((value, "pattern"))
                continue
            if "\n" not in word:
                cands.append((word, "run" if index in runs else "word"))
                if "=" in word:
                    cands.append((word.split("=", 1)[1], "word"))
                if ":" in word[2:] and word.startswith(("-", "/")):
                    cands.append((word.split(":", 1)[1], "word"))
            if was_quoted and re.search(r"['\"(]", word) and index not in runs:
                for m in _CODE_STRING_RX.finditer(word[:20000]):
                    cands.append((m.group(1) or m.group(2), "code"))
        if _RULES_TEXT_RX.search(segment) and self.project_dir:
            cands.append((self.rules_dir, "word"))
        for cand, kind in cands[:300]:
            cand = cand.strip().strip("\"'")
            if not cand or cand.startswith("-") or "://" in cand or len(cand) > 1024:
                continue
            forms = [cand] + ([cand.replace("\\", "/")] if os.sep == "/" and "\\" in cand else [])
            for form in forms:
                names = [form]
                if re.search(r"[*?\[]", form):
                    stem = re.split(r"[*?\[]", form)[0]
                    names = [os.path.dirname(stem) or stem]
                    # what the wildcard names on disk, within a budget for the whole call (a line of 200 wildcards
                    # over a folder of 30,000 files must not cost the hook its seconds); the folder in front of the
                    # wildcard is looked at in any case
                    budget = self._glob_budget
                    if budget[0] > 0 and time.time() < budget[1]:
                        budget[0] -= 1
                        try:
                            base = form if os.path.isabs(form) else os.path.join(cwd, form)
                            for n, hit in enumerate(glob.iglob(base)):
                                names.append(hit)
                                if n >= 200 or time.time() > budget[1]:
                                    break
                        except (OSError, ValueError, re.error):
                            pass
                for name in names:
                    try:
                        full = self._abs(_expand_home(name), cwd)
                    except (ValueError, OSError):
                        continue
                    if full in seen:
                        continue
                    seen.add(full)
                    if self.is_rules_path(full):
                        found.append(full)
                    elif kind != "pattern" and (self.custom_hit(full) or os.path.normcase(full) in (
                            os.path.normcase(os.path.realpath(self.p.agentkit_dir)),
                            os.path.normcase(os.path.realpath(os.path.join(self.p.agentkit_dir, "custom"))))):
                        found.append(full)
                    elif kind != "run" and self.hooks_stand_on(full) and (
                            kind == "code" or os.path.lexists(full) or
                            not self._under(full, os.path.normcase(os.path.realpath(self.p.agentkit_dir)))):
                        # (in AgentKit/ a plain word counts only when it names what is there: with the folder
                        # itself as the place a command runs in, every word of the command would be "a file in it";
                        # a name inside code, and an agent's settings file, count also when the file is new)
                        found.append(full)
        return found

    def _reads_only(self, segment, words, redirects, powershell, cwd):
        """(None, "") when this one command only reads (the read-only roles' list), or records without changing a
        file (git add, git commit, a snapshot by `uak backup`); else ("deny", why) for a known writer and ("ask",
        why) for a program the list does not know."""
        cmd = _command_words(words)
        if cmd:
            verb = _plain_verb(cmd[0])
            if verb == "git":
                sub = next((w for i, w in enumerate(cmd[1:]) if not w.startswith("-") and
                            cmd[i] not in _GIT_VALUE_OPTS), "")
                if sub in _INDEX_ONLY_GIT:
                    return None, ""
            if _program_name(cmd[0]) in ("uak", "agentkit") and "backup" in cmd[1:4] and "--restore" not in cmd:
                return None, ""
            if verb in ("tar", "bsdtar"):
                first = next((w for w in cmd[1:] if not w.startswith("--")), "")
                extracts = bool(re.match(r"^-?[A-Za-z]*x", first)) or any(w in ("--extract", "--get") for w in cmd)
                if not extracts:
                    return None, ""         # packing or listing: it reads what it names
                return "deny", "`tar -x` unpacks files into the folder it names"
            if verb in _ARCHIVE_PACKERS and not (verb.startswith("7z") and any(w in ("x", "e") for w in cmd[1:3])):
                return None, ""
        try:
            verdict = readonly_shell_verdict(segment, powershell, cwd)
        except (ValueError, IndexError, RecursionError):
            verdict = ("ask", "the hook cannot read it")
        if verdict[0] == "ask" and cmd and (_plain_verb(cmd[0]) in _CHANGERS or _plain_verb(cmd[0]).startswith("7z")):
            verdict = ("deny", "`%s` changes the files it names" % _plain_verb(cmd[0]))
        if verdict[0] is None and any(re.search(r"[$`%]|UAKSUBST", t) for t in redirects):
            return "deny", "it writes to a file whose name the hook cannot see"
        return verdict

    def _parser_reads_operands(self, segment, words, cwd, powershell=False):
        """True when the hook's own reading of write targets knows this command's operands (cp, mv, rm, tee, sed -i
        with a quoted script, the PowerShell file cmdlets...): classify_path then judges each target, so a protected
        path it only reads FROM (cp FILE elsewhere) is no change. Not for a program that makes a link or extracts an
        archive: the name it makes is a second way to the file, or an archive may unpack protected paths."""
        cmd = _command_words(words)
        if not cmd or _plain_verb(cmd[0]) in _LINK_MAKERS or _plain_verb(cmd[0]) in ("tar", "bsdtar") or \
                re.search(r"[$`%]|UAKSUBST", segment):
            return False            # (an operand that is a variable or another command's output: not known)
        try:
            return any(verb != "redirect" for verb, _t in shell_write_targets(segment, cwd, powershell=powershell))
        except (ValueError, IndexError, RecursionError):
            return False

    def _named_verdict(self, full, verdict, handed_on):
        """(decision, reason) for a protected place a command names while it is not known to only read."""
        why = verdict[1] or "it is not a command that only reads"
        how = "hands on to a command that does not only read" if handed_on else "names"
        if self.is_rules_path(full):
            return "deny", ("This command %s %s, which holds the project's rules for agents (the switches of "
                            "AgentKit's checks, the human's own lists, or the copy the human accepted), and %s. "
                            "Agents never change the rules: the human does, on the Project rules page of the UE "
                            "AgentKit app. To read a rule file, use a command that only reads (cat, type, grep)."
                            % (how, self.rel(full), why))
        stands = self.hooks_stand_on(full)
        if stands:
            if verdict[0] == "ask" or why.lstrip("`").startswith(_PERMISSION_PROGRAMS) or "settings" in stands:
                # (an agent's settings file: a question, as its stock rule asks for a write the hook can read)
                return "ask", ("This command %s %s, which is %s, and the hook cannot tell what it does to it (%s): "
                               "the human decides. Without it no hook runs, or the hooks are switched off."
                               % (how, self.rel(full), stands, why))
            return "deny", ("This command %s %s, which is %s, and %s: agents do not change it (a hook that cannot "
                            "start checks nothing). A change to AgentKit itself is the human's: report it."
                            % (how, self.rel(full), stands, why))
        hit = self.custom_hit(full)
        if hit:
            decision, text, _how = hit
            name = "never-touch" if decision == "deny" else "ask-first"
            if verdict[0] == "ask" or decision == "ask":
                return "ask", ("This command %s %s, which is on this project's %s list (`%s`), and the hook cannot "
                               "tell whether it changes it (%s): the human decides. To only read it, use a command "
                               "that only reads (cat, type, grep, git diff)." % (how, self.rel(full), name, text,
                                                                               why))
            return "deny", ("This command %s %s, which is on this project's never-touch list (`%s`), and %s: "
                            "agents do not change, delete or move it. The human set this on the Project rules "
                            "page of the UE AgentKit app (AgentKit/custom/%s)." % (how, self.rel(full), text, why,
                                                                                   CUSTOM_RULES_FILE))
        return "ask", ("This command %s %s as a whole, which holds the project's rules for agents "
                       "(AgentKit/custom/hooks/, AgentKit/custom/%s), and %s: that needs the human's yes."
                       % (how, self.rel(full), CUSTOM_RULES_FILE, why))

    def named_decisions(self, call):
        """10.3: [(decision, reason)] for the protected places a shell line names in a command whose write targets
        the hook's own reading does not find: `perl -pi`, `python -c`, `git mv`, `git checkout -- PATH`, `tar -x -C`,
        `unzip -d`, `dd of=`, `chmod`, a hard link, `find PATH | xargs sed -i` (the names come through the pipe).
        The review of 10.2 switched every check off with one such line. A command that only reads passes."""
        out = []
        if call.kind != "shell" or not call.command:
            return out
        powershell = _is_powershell_call(call)
        start = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir
        texts = [call.command] + nested_commands(call.command, powershell=powershell)[:6]
        spent = [0]
        self._glob_budget = [24, time.time() + 0.4]
        for text in texts:
            out.extend(self._named_line(text, start, powershell, spent))
        return [d for d in out if d and d[0]]

    def _named_line(self, text, start, powershell, spent, depth=0):
        """named_decisions for one command text. What $( ), backquotes and <( ) print goes into the command around
        them, so the places they name count as named by that command (sed -i ... $(find DIR), echo x > $(echo
        FILE)); the commands inside are judged as a line of their own too."""
        out, extra = [], []
        try:
            if depth < 3 and _has_substitution(text, powershell):
                split = _split_substitutions(text, powershell)
                if split:
                    text, inner = split
                    for part in inner[:8]:
                        out.extend(self._named_line(part, start, powershell, spent, depth + 1))
                        for _sep, seg in shell_segments(part, powershell):
                            words, _redirects, quoted = _shell_words(seg, powershell)
                            extra += self._named_paths(seg, words, quoted, start)
            segments = shell_segments(text, powershell)
        except (ValueError, IndexError, RecursionError):
            return out
        cwd, pipe, carried, linked, uak_vars = start, [], [], [False], {}
        for sep, seg in segments + [(";", "")]:
            if sep != "|" and pipe:
                out.extend(self._named_pipe(pipe, cwd, powershell, spent, extra, carried, linked, uak_vars))
                if extra and any("UAKSUBST" in p[0] for p in pipe):
                    # `for f in $(find DIR)`, `F=$(ls DIR)`: the names go on to the commands that follow in the line
                    carried = list(extra)
                for p in pipe:
                    if _ASSIGN_SEGMENT_RX.match(p[0]):
                        # 10.55 (M40): plain literal `K=AgentKit/tools/uak` is tracked in uak_vars so `$K handoff`
                        # runs uak without falsely flagging AgentKit/tools/uak as a modified file, while any non-call
                        # use (`rm "$K"`, `open('$K','w')`, `> "$K"`) or reassignment stays guarded.
                        p_words = p[1]
                        is_export = bool(p_words and p_words[0].lower() == "export")
                        plain_assign = p_words[1:] if p_words and p_words[0].lower() in (
                            "export", "local", "declare", "readonly", "typeset") else p_words
                        m_uak = (re.match(r"^([A-Za-z_]\w*)=(.+)$", plain_assign[0])
                                 if not powershell and len(plain_assign) == 1 else None)
                        if m_uak and not re.search(r"[$`(]|UAKSUBST", m_uak.group(2)) and \
                                _program_name(m_uak.group(2)) in _UAK_ALL_PROGRAMS:
                            try:
                                full_uak = self._abs(_expand_home(m_uak.group(2)), cwd)
                            except (ValueError, OSError):
                                full_uak = ""
                            if full_uak:
                                uak_vars[m_uak.group(1)] = (m_uak.group(2), full_uak, is_export)
                                if is_export and full_uak not in carried:
                                    carried = carried + [full_uak]
                                continue
                        # Any other assignment: invalidate any reassigned uak_vars entry and carry named paths
                        for w in plain_assign:
                            m_any = re.match(r"^\$?(?:env:)?([A-Za-z_]\w*)=", w, re.I)
                            if m_any:
                                uak_vars.pop(m_any.group(1), None)
                        # F=PATH; cmd "$F": the place the variable holds is named by what follows in the line
                        carried = carried + [f for f in self._named_paths(p[0], p[1], p[3], cwd) if f not in carried]
                first = _command_words(pipe[0][1])
                if len(pipe) == 1 and len(first) >= 2 and _plain_verb(first[0]) in (
                        "cd", "chdir", "pushd", "set-location", "sl", "push-location"):
                    try:
                        there = self._abs(_expand_home(first[-1]), cwd)
                        if os.path.isdir(there):
                            cwd = there
                    except (ValueError, OSError):
                        pass
                pipe = []
            if seg and spent[0] < 4000:
                words, redirects, quoted = _shell_words(seg, powershell)
                pipe.append((seg, words, redirects, quoted))
        return out

    @staticmethod
    def _tree_dest(cmd):
        """The destination word of a command that copies a tree INTO its destination (rsync, robocopy, xcopy, cp -T,
        mv -T): the files land in that folder itself, not in a new folder below it. None for any other command."""
        if not cmd:
            return None
        verb = _plain_verb(cmd[0])
        plain = [w for w in cmd[1:] if not w.startswith("-") and not re.match(r"^/[A-Za-z]{1,6}(?::\S*)?$", w)]
        if verb == "robocopy":
            return plain[1] if len(plain) > 1 else None
        if verb in ("rsync", "xcopy") or (verb in ("cp", "mv", "copy-item", "move-item") and
                                           any(w in ("-T", "--no-target-directory") for w in cmd[1:])):
            return plain[-1] if len(plain) > 1 else None
        return None

    def _named_pipe(self, pipe, cwd, powershell, spent, extra=(), carried=(), linked=None, uak_vars=None):
        """named_decisions for the commands of one pipe (a single command is a pipe of one). extra: the places
        named inside a $( ) of this line."""
        named = []
        for seg, words, _redirects, quoted in pipe:
            spent[0] += len(words)
            named.append(self._named_paths(seg, words, quoted, cwd) if spent[0] < 4000 else [])
        linked = linked if linked is not None else [False]
        uak_vars = uak_vars or {}
        out, upstream = [], list(carried)
        for (seg, words, redirects, _quoted), own in zip(pipe, named):
            cmd = _command_words(words)
            verb = _plain_verb(cmd[0]) if cmd else ""
            links = verb in _LINK_MAKERS and (verb != "new-item" and verb != "ni" or
                                              re.search(r"link|junction", seg, re.I)) and \
                (verb != "fsutil" or "hardlink" in seg.lower())
            if linked[0] and not links and (redirects or self._reads_only(seg, words, redirects, powershell,
                                                                          cwd)[0] is not None):
                # a link made earlier in this same line is not there yet when the hook looks, so a write through it
                # shows as a write to some other place (ln -s PROJECT /tmp/p && echo x > /tmp/p/AgentKit/...)
                out.append(("ask", "This line makes a link and then changes files in the same line. The hook "
                                   "cannot see where a write through the new link lands (the link is not there "
                                   "yet when it looks), so the human decides. Make the link in one command and "
                                   "use it in the next: then every write is checked as usual."))
                linked[0] = False
            if links:
                linked[0] = True
        if not any(named) and not extra and not carried and not uak_vars:
            return out
        for (seg, words, redirects, _quoted), own in zip(pipe, named):
            cmd = _command_words(words)
            exempt_paths = set()
            extra_uak_own = []
            for vname, (_vval, full_uak, _is_exp) in uak_vars.items():
                var_rx = re.compile(r"\$\{?" + re.escape(vname) + r"(?:\}|(?![A-Za-z0-9_]))")
                is_cmd0 = bool(cmd and re.match(r"^\$\{?" + re.escape(vname) + r"\}?$", cmd[0]))
                in_args = any(var_rx.search(w) for w in cmd[1:]) if cmd else False
                in_redir = any(var_rx.search(r) for r in redirects)
                if is_cmd0 and not in_args and not in_redir:
                    exempt_paths.add(full_uak)
                elif var_rx.search(seg):
                    extra_uak_own.append(full_uak)
            verdict = self._reads_only(seg, words, redirects, powershell, cwd)
            if verdict[0] is None:
                if cmd and _plain_verb(cmd[0]) in _NAME_LISTERS:
                    upstream += own         # names it hands on (find DIR | xargs ..., ls DIR | while read ...)
                continue
            for full in upstream:
                if full not in exempt_paths:
                    out.append(self._named_verdict(full, verdict, True))
            understood = self._parser_reads_operands(seg, words, cwd, powershell)
            dest = self._tree_dest(cmd)
            seg_own = list(own)
            if dest is not None:
                seg_own, understood = self._named_paths(dest, [dest], [False], cwd), False
            if "UAKSUBST" in seg:
                seg_own = seg_own + [f for f in extra if f not in seg_own]
            if extra_uak_own:
                seg_own = seg_own + [f for f in extra_uak_own if f not in seg_own]
            if seg_own and not understood:
                for full in seg_own:
                    out.append(self._named_verdict(full, verdict, False))
        return out

    def _content_path_file(self, mount, rest):
        """The project folder a content path stands for: /Game/A/B is Content/A/B; /Plugin/A is that plugin's
        Content/A when the project has the plugin. None for the engine's own places."""
        low = mount.lower()
        if low == "game":
            return os.path.join(self.p.dir, "Content", *[x for x in rest.split("/") if x])
        if low in _ENGINE_MOUNTS:
            return None
        for pattern in (os.path.join(self.p.dir, "Plugins", mount, "Content"),
                        os.path.join(self.p.dir, "Plugins", "*", mount, "Content")):
            for found in glob.glob(pattern)[:2]:
                return os.path.join(found, *[x for x in rest.split("/") if x])
        return None

    def named_editor_decisions(self, call):
        """10.3: the wall and the owner's lists for a call to the Unreal editor (the editor link). Assets are
        changed through the editor, so a never-touch folder under Content/ meant nothing in 10.2 for the one way
        agents change what is in it. What the call's arguments name is read: content paths (/Game/Core/BP_Hero is
        Content/Core/BP_Hero.uasset), file paths, and both inside a script's or a console command's text. A call
        that only reads passes."""
        effect, label = self.editor_call_effect(call)
        if effect in ("read", "gate"):
            return []
        try:
            text = "\n".join(text_values(call.input))[:200000]
        except (TypeError, ValueError, RecursionError):
            return []
        going = bool(_GOING_WORDS_RX.search(text)) or bool(_GOING_WORDS_RX.search(call.mcp_tool or call.tool or ""))
        cands, seen = [], set()
        for m in _CONTENT_PATH_RX.finditer(text):
            base = self._content_path_file(m.group(1), (m.group(2) or "").split(".")[0].rstrip("/ "))
            if base:
                cands += [base, base + ".uasset", base + ".umap"]
        strings = [v for v in text.split("\n") if 0 < len(v) <= 1024]
        strings += [m.group(1) or m.group(2) for m in _CODE_STRING_RX.finditer(text)]
        for s in strings[:400]:
            s = s.strip()
            if not s or "://" in s or not re.search(r"[\\/.]", s) or s.startswith("/Game/"):
                continue
            s = s.replace("\\", "/") if os.sep == "/" else s
            first = re.split(r"[\\/]", s.lstrip("./\\"))[0]
            if os.path.isabs(s) or (first and os.path.lexists(os.path.join(self.p.dir, first))):
                cands.append(s if os.path.isabs(s) else os.path.join(self.p.dir, s))
        out = []
        for cand in cands[:600]:
            try:
                full = self._abs(cand, self.p.dir)
            except (ValueError, OSError):
                continue
            if full in seen:
                continue
            seen.add(full)
            if self.is_rules_path(full):
                out.append(("deny", "This editor call (%s) names %s, which holds the project's rules for agents, "
                                    "in a script or command that changes something: agents never change the "
                                    "rules. The human does, on the Project rules page of the UE AgentKit app."
                            % (label, self.rel(full))))
                continue
            hit = self.custom_hit(full, going)
            if not hit:
                continue
            decision, entry, how = hit
            name = "never-touch" if decision == "deny" else "ask-first"
            shown = self.rel(full)
            if decision == "ask" or effect == "unknown" or how == "unknown":
                out.append(("ask", "This editor call (%s) names %s, which %s this project's %s list (`%s`)%s: the "
                                   "human decides. The human set this list on the Project rules page of the UE "
                                   "AgentKit app (AgentKit/custom/%s)." % (
                                       label, shown, "is on" if how == "fits" else "may hold what is on", name,
                                       entry, ", and the hook cannot tell whether the call changes it"
                                       if effect == "unknown" else "", CUSTOM_RULES_FILE)))
            else:
                out.append(("deny", "This editor call (%s) names %s, which %s this project's never-touch list "
                                    "(`%s`): agents do not change, delete or move it, in the editor either. The "
                                    "human set this on the Project rules page of the UE AgentKit app "
                                    "(AgentKit/custom/%s)." % (label, shown, "is on" if how == "fits" else
                                                                "holds what is on", entry, CUSTOM_RULES_FILE)))
        return out

    # -- the editor's MCP servers ---------------------------------------------------------------------------------
    def mcp_config_dirs(self, cwd=None):
        """The folders whose MCP client files an agent may read: the folder agents are opened in, the project folder,
        and the call's own folder with its parents up to the workspace (Claude Code finds .mcp.json in parent
        folders)."""
        dirs = [self.workspace, self.project_dir]
        cur = os.path.normcase(os.path.realpath(cwd)) if cwd and os.path.isdir(cwd) else ""
        while cur and self._under(cur, self.workspace) and cur not in dirs:
            dirs.append(cur)
            cur = os.path.dirname(cur)
        return dirs

    def editor_servers(self, cwd=None):
        """{server name as hosts spell it: why} of the MCP servers the project's client files connect to the editor
        (editor_mcp_entries: named like it, Epic's proxy, or a URL at the editor's port). Read once per hook run."""
        if self._editor_servers is None:
            found = {}
            port = self.p.editor_port if self.p.editor_link != "none" else None
            ports = set([int(port)]) if isinstance(port, int) and port else set()
            for d in self.mcp_config_dirs(cwd):
                for _agent, rel, fmt, table in MCP_CLIENT_FILES:
                    servers = mcp_file_servers(os.path.join(d, *rel.split("/")), fmt, table)
                    for entry in editor_mcp_entries(servers, port) if servers else []:
                        found.setdefault(_server_key(entry["name"]), entry["why"])
                        ports.update(entry["ports"])
            self._editor_servers = found
            self._editor_ports = ports
        return self._editor_servers

    def _resolve_editor_mcp(self, call):
        """Resolve (server, real_tool, source) for an MCP call reaching the Unreal editor.
        Handles single-underscore hosts (gemini/antigravity) where server names containing '_' (for example 'ue_get' ->
        'mcp_ue_get_update_all') were split at the first '_' by mcp_tool_parts(). Matches BOTH project editor_servers
        and user_editor_servers sorted longest-prefix-first and slices real_tool from original-case call.tool so
        CamelCase is preserved for _TOOL_WORDS_RX. source is 'editor', 'project', 'name', 'user', or ''."""
        if call.kind == "editor":
            return (call.mcp_server or EDITOR_SERVER, call.editor_tool or call.mcp_tool or call.tool, "editor")
        if not call.mcp_server:
            return ("", "", "")
        proj_srvs = self.editor_servers(call.cwd)
        raw_tool = str(call.tool or "")
        low_tool = raw_tool.lower()
        if call.format in ("gemini", "antigravity") and low_tool.startswith("mcp_"):
            user_srvs = self.user_editor_servers(call)
            raw_rest = raw_tool[4:]
            low_rest = raw_rest.lower()
            cands = []
            for src, srvs in (("project", proj_srvs), ("user", user_srvs)):
                for srv in srvs:
                    cands.append((srv, srv, src))
                    alt = srv.replace("-", "_")
                    if alt != srv:
                        cands.append((alt, srv, src))
            for known_prefix in ("unreal-mcp-proxy", "unreal_mcp_proxy", "unreal-mcp", "unreal_mcp"):
                cands.append((known_prefix, known_prefix, "name"))
            order = {"project": 0, "user": 1, "name": 2}
            cands.sort(key=lambda item: (-len(item[0]), order[item[2]], item[0]))
            for prefix, srv, src in cands:
                if prefix and low_rest.startswith(prefix + "_") and len(raw_rest) > len(prefix) + 1:
                    return (srv, raw_rest[len(prefix) + 1:], src)
        key = _server_key(call.mcp_server)
        tool = call.mcp_tool or call.editor_tool or call.tool
        if key in proj_srvs:
            return (call.mcp_server, tool, "project")
        if editor_server_name(call.mcp_server):
            return (call.mcp_server, tool, "name")
        user_srvs = self.user_editor_servers(call)
        if key in user_srvs:
            return (call.mcp_server, tool, "user")
        return ("", "", "")

    def is_editor_call(self, call):
        """True when the call goes to the Unreal editor's MCP server, whatever the server is named."""
        _srv, _tool, src = self._resolve_editor_mcp(call)
        return src in ("editor", "project", "name")

    def user_editor_servers(self, call):
        """{server name as hosts spell it: why} of the MCP servers that Claude Code's or Antigravity's global user
        config connects to the editor (~/.claude.json or ~/.gemini/config/mcp_config.json). Read once per hook run;
        a file that is missing, too big or unreadable counts as empty."""
        if self._user_servers is None:
            found = {}
            port = self.p.editor_port if self.p.editor_link != "none" else None
            folders = [os.environ.get("CLAUDE_CONFIG_DIR") or "", os.path.expanduser("~")]
            here = set(os.path.normcase(os.path.realpath(d)) for d in self.mcp_config_dirs(call.cwd))
            for folder in folders if call.format == "claude" else []:
                path = os.path.join(folder, ".claude.json") if folder else ""
                try:
                    if not path or not os.path.isfile(path) or os.path.getsize(path) > 16 * 1024 * 1024:
                        continue
                    doc = loads_json_lenient(read_text(path))
                except (OSError, IOError, ValueError, RecursionError, MemoryError):
                    continue
                if not isinstance(doc, dict):
                    continue
                tables = [doc.get("mcpServers")]
                projects = doc.get("projects")
                for key, node in (projects.items() if isinstance(projects, dict) else []):
                    if isinstance(node, dict) and os.path.normcase(os.path.realpath(str(key))) in here:
                        tables.append(node.get("mcpServers"))
                for table in tables:
                    if isinstance(table, dict):
                        for entry in editor_mcp_entries(dict((str(k), v) for k, v in table.items()), port):
                            found.setdefault(_server_key(entry["name"]), entry["why"] + " in Claude Code's own "
                                             "config (~/.claude.json)")
                            self._editor_ports.update(entry["ports"])
            if call.format == "antigravity":
                gpath = os.path.join(os.path.expanduser("~"), ".gemini", "config", "mcp_config.json")
                try:
                    if os.path.isfile(gpath) and os.path.getsize(gpath) <= 16 * 1024 * 1024:
                        gservers = mcp_file_servers(gpath, "json", "mcpServers")
                        for entry in editor_mcp_entries(gservers, port) if gservers else []:
                            found.setdefault(_server_key(entry["name"]), entry["why"] + " in Antigravity's global "
                                             "config (~/.gemini/config/mcp_config.json)")
                            self._editor_ports.update(entry["ports"])
                except (OSError, IOError, ValueError, RecursionError, MemoryError):
                    pass
            self._user_servers = found
        return self._user_servers

    def maybe_editor_call(self, call):
        """True for a call to an MCP server that no project file names as the editor's, when it still looks like
        the editor's: its tool is one of AgentKitBridge's or shaped like Epic's (editor_like_call), or Claude Code's
        or Antigravity's global config points the server at the editor (user_editor_servers)."""
        if not call.mcp_server:
            return False
        _srv, _tool, src = self._resolve_editor_mcp(call)
        return src == "user" or editor_like_call(call)

    def own_data_dirs(self, call):
        """The folders under the home folder where the calling agent keeps its own work files, which it writes with
        its normal file tools: Gemini CLI's plans (Plan Mode saves them in ~/.gemini/tmp/<project>/<session>/plans/;
        docs/cli/plan-mode.md), Antigravity's plans, task lists and scratch files (the `brain` folder of its data
        folder, and the conversation's artifactDirectoryPath; antigravity.google/docs/hooks), and Claude Code's
        plans, auto memory and background-session scratch files (~/.claude/plans/, ~/.claude/projects/<project>/
        memory/, ~/.claude/jobs/<id>/tmp/, also below CLAUDE_CONFIG_DIR; code.claude.com/docs/en/permission-modes
        lists them as paths Claude Code itself writes without asking). A write there is not "outside the project":
        it is the agent's notebook. Kept narrow on purpose: never the project, the engine, or the rest of the home
        folder (the agents' settings and MCP files in ~/.gemini and ~/.claude stay asked about). A `*` in an entry
        stands for one folder name. When the agent's data folder is a link to another place (settings kept on
        another drive), the place it points to counts too, unless that is the home folder or a folder above it."""
        homes = [os.path.expanduser("~")]
        if call.format == "gemini" and os.environ.get("GEMINI_CLI_HOME"):
            homes.append(os.environ["GEMINI_CLI_HOME"])
        homes = [os.path.normcase(os.path.realpath(h)) for h in homes if h and os.path.isabs(h)]

        def roots(*parts):
            """<home>/parts for every home folder, and where that folder really is when it is a link."""
            found = []
            for h in homes:
                root = os.path.join(h, *parts)
                found.append(root)
                real = os.path.normcase(os.path.realpath(root))
                if real != root and not any(self._under(x, real) for x in homes):
                    found.append(real)
            return found

        out = []
        if call.format == "gemini":
            out = [os.path.join(r, "tmp") for r in roots(".gemini")]
            plans = os.environ.get("GEMINI_PLANS_DIR") or ""
            if plans and os.path.isabs(plans):
                plans = os.path.normcase(os.path.realpath(plans))
                if any(self._under(plans, r) and plans != r for r in roots(".gemini")):
                    out.append(plans)
        elif call.format == "antigravity":
            data = [r for name in ("antigravity", "antigravity-cli", "antigravity-ide", "jetski")
                    for r in roots(".gemini", name)]
            out = [os.path.join(r, "brain") for r in data] + [os.path.join(r, "*", "brain") for r in roots(".gemini")]
            own = call.payload.get("artifactDirectoryPath")
            if isinstance(own, str) and own.strip():
                own = os.path.normcase(os.path.realpath(os.path.expanduser(own.strip())))
                gemini_roots = roots(".gemini")
                if any(self._under(own, r) and own != r for r in data) or (
                        any(self._under(own, r) and own != r for r in gemini_roots) and
                        "brain" in own.replace("\\", "/").lower().split("/")):
                    out.append(own)
        elif call.format == "claude":
            config = roots(".claude")
            other = os.environ.get("CLAUDE_CONFIG_DIR") or ""
            if other and os.path.isabs(other):
                other = os.path.normcase(os.path.realpath(other))
                if not any(self._under(x, other) for x in homes):
                    config.append(other)
            for r in config:
                out += [os.path.join(r, "plans"), os.path.join(r, "projects", "*", "memory"),
                        os.path.join(r, "jobs", "*", "tmp")]
            # its temp folder, unless the project itself is in there (then it is no scratch area: a project in a temp
            # folder keeps the rule that a write outside it is asked about)
            out += [d for d in claude_temp_dirs() if not (self._in_pattern(self.project_dir, d) or
                                                          self._in_pattern(self.workspace, d))]
        return tuple(d for d in out if not self._under(d, self.project_dir) and not self._under(d, self.workspace))

    def _in_pattern(self, full, d):
        """True when `full` is `d` or inside it; a `*` in `d` stands for one folder name."""
        if not full:
            return False
        if "*" not in d:
            return self._under(full, d)
        return bool(re.match("".join(r"[^/\\]+" if x == "*" else re.escape(x) for x in re.split(r"(\*)", d)) +
                             r"(?:[/\\]|$)", os.path.normcase(full)))

    def in_own_dirs(self, full):
        """True when `full` is inside one of the calling agent's own data folders (own_data_dirs)."""
        for d in self._own_dirs:
            if "*" not in d:
                if self._under(full, d):
                    return True
            elif re.match("".join(r"[^/\\\\]+" if x == "*" else re.escape(x) for x in re.split(r"(\*)", d)) +
                          r"(?:[/\\\\]|$)", os.path.normcase(full)):
                return True
        return False

    def is_mcp_config(self, full):
        """The MCP client file `full` is, as agents name it ("" when it is none): one of MCP_CLIENT_FILES in the
        folder agents are opened in or in the project folder, or a .mcp.json anywhere in between (Claude Code reads
        those from parent folders too)."""
        norm = os.path.normcase(full)
        for d in (self.workspace, self.project_dir):
            for _agent, rel, _fmt, _table in MCP_CLIENT_FILES:
                if norm == os.path.normcase(os.path.join(d, *rel.split("/"))):
                    return rel
        if os.path.basename(norm) == ".mcp.json" and (self._under(full, self.workspace) or
                                                      self._under(full, self.project_dir)):
            return ".mcp.json"
        return ""

    # -- paths --------------------------------------------------------------------------------------------------
    def _remap_worktree(self, full):
        """10.46 / 10.55: if `full` sits inside a linked git worktree of this project's main repository (including
        Claude Code's `.claude/worktrees/<name>/` nested inside the repo, or external linked worktrees), map it onto
        its equivalent path inside the active project root so never-touch, ask-first, delete-project-files,
        rules_guard, kit-files, Config/*.ini, and strict-delegation always apply."""
        if not self.main_repo_root:
            return full
        parent = full if os.path.isdir(full) else os.path.dirname(full)
        key = os.path.normcase(parent)
        if key not in self._wt_cache:
            self._wt_cache[key] = _git_worktree_main(parent)
        wt_root, main_root = self._wt_cache[key]
        if wt_root and main_root and os.path.normcase(main_root) == self.main_repo_root:
            self_wt = getattr(self.p, "worktree_root", None)
            if self_wt and os.path.normcase(wt_root) == os.path.normcase(self_wt):
                return full
            target_root = self_wt if self_wt else main_root
            try:
                rel = os.path.relpath(full, wt_root)
                return os.path.realpath(os.path.normpath(os.path.join(target_root, rel)))
            except ValueError:
                pass
        return full

    def _abs(self, path, cwd):
        if not os.path.isabs(path):
            # the call's own folder, also when it is not there (yet): a path in it is still not a path in the project
            base = cwd if cwd and (os.path.isdir(cwd) or os.path.isabs(cwd)) else self.p.dir
            path = os.path.join(base, path)
        full = os.path.realpath(os.path.normpath(path))
        return self._remap_worktree(full)

    def _under(self, full, root):
        if not root:
            return False
        full_n = os.path.normcase(full)
        root = root.rstrip(os.sep)
        return full_n == root or full_n.startswith(root + os.sep)

    def rel(self, full):
        """Path relative to the project folder (posix), or the absolute path when outside it."""
        if self._under(full, self.project_dir):
            return os.path.relpath(full, self._project_real).replace(os.sep, "/")
        return full.replace(os.sep, "/")

    def rel_ws(self, full):
        if self._under(full, self.workspace):
            return os.path.relpath(full, self.workspace).replace(os.sep, "/")
        return None

    def classify_path(self, path, cwd, verb=None, shell=False):
        """(decision, reason) for writing or deleting `path`, or (None, "") when nothing applies. 10.2: first the
        wall round the rules themselves, then the owner's own lists, then the stock rules that are switched on
        (_classify_stock). The strongest answer wins: deny before ask."""
        full = self._abs(_expand_home(path) if shell else path, cwd)
        inside = self._under(full, self.project_dir)
        rel = self.rel(full)
        lower_parts = [x.lower() for x in rel.split("/")]
        going = bool(verb) and (verb in DELETE_VERBS or verb.startswith("mv-from"))
        guard = self.rules_guard(full, lower_parts, inside, going, shell)
        own_file = "/".join(lower_parts) not in ("agentkit", "agentkit/custom")
        if guard and guard[0] == "deny" and own_file:
            return guard            # a switch file or the owner's lists: the wall's own words
        stock = self._classify_stock(path, cwd, verb, shell, _resolved=(full, rel, inside, lower_parts))
        if stock[0] == "deny":
            return stock            # (the AgentKit folder as a whole keeps the words it always had)
        if guard and guard[0] == "deny":
            return guard
        mine = self.custom_path(full, going)
        if mine and mine[0] == "deny":
            return mine
        return stock if stock[0] else (guard or mine or stock)

    def _classify_stock(self, path, cwd, verb=None, shell=False, _resolved=None):
        """classify_path's stock rules (agent-safety), each one only while its switch is on.
        verb: the shell verb for a shell write target (deletions ask instead of hitting the binary-asset deny);
        shell: a shell target outside the project is not asked about (agents write scratch files there), but for
        the few places outside_guarded names; ~ and $HOME at its start stand for the home folder, as in a shell."""
        if _resolved is not None:
            full, rel, inside, lower_parts = _resolved
            parts = rel.split("/")
        else:
            if shell:
                path = _expand_home(path)
            full = self._abs(path, cwd)
            rel = self.rel(full)
            parts = rel.split("/")
            lower_parts = [x.lower() for x in parts]
            inside = self._under(full, self.project_dir)
        name = parts[-1]
        ext = os.path.splitext(name)[1].lower()
        in_ws = self._under(full, self.workspace)
        # a mv source leaves its place: for an asset (or a folder under Content/) that is a delete, for a text file
        # a rename that the destination's own checks cover
        moved_away = False
        if verb and verb.startswith("mv-from>"):
            target = self._abs(verb[len("mv-from>"):], cwd)
            moved_away = not self._under(target, self.project_dir) and not self._under(target, self.workspace)
            verb = "mv-from"
        moved_asset = verb == "mv-from" and (moved_away or ext in BINARY_ASSET_EXTS or
                                             (inside and lower_parts[0] == "content" and not ext))
        deleting = verb in DELETE_VERBS or moved_asset
        if inside and lower_parts == ["agentkit", ".local"] and (deleting or verb == "mv-from"):
            # 10.3: the folder as a whole. 10.2 guarded what is in it by name, so only the "recursive delete"
            # question (the Version control switch) stood before `rm -rf AgentKit/.local`, and nothing before a move
            if self.on("snapshots"):
                return "ask", ("%s holds the snapshots `uak backup` keeps (the way back when a change goes wrong) "
                               "and AgentKit's records of this computer: deleting or moving it needs the human's "
                               "yes (agent-safety)." % rel)
            if self.on("kit-files"):
                return "deny", ("%s holds AgentKit's machine state (the hook log, session and machine records, the "
                                "Python it starts with); agents do not delete or move it." % rel)
        if inside and lower_parts[:3] == ["agentkit", ".local", "backups"] and (deleting or verb == "mv-from") and \
                self.on("snapshots"):
            # 7.1: snapshots are the safety net (the only one without version control): an agent deleting or moving
            # one, the index or the whole folder needs the human's yes
            return "ask", ("%s is part of the snapshots `uak backup` keeps (the way back when a change goes wrong): "
                           "deleting or moving it needs the human's yes (agent-safety)." % rel)
        if inside and lower_parts[:3] == ["agentkit", ".local", "backups"] and not deleting and self.on("snapshots"):
            # the sanctioned snapshot folder (`uak backup`): machine-local, ignored by VCS. A new copy there is fine;
            # an existing snapshot and the index are not (6.9: a changed snapshot went back over its file through
            # `uak backup --restore`, a way round every rule on that file). 7.1: nor is anything inside a folder
            # `uak backup` made itself (a folder copy over it, `cp -r Source backups/<stamp>/`, replaced snapshots)
            if (len(parts) == 4 and lower_parts[3] == "index.jsonl") or os.path.isfile(full) or \
                    (len(parts) >= 4 and _STAMP_DIR_RX.match(parts[3]) and
                     os.path.isdir(os.path.join(self.project_dir, *parts[:4]))):
                return "deny", ("%s is a snapshot `uak backup` took (or its index): agents never change one, because "
                                "`uak backup --restore` puts it back over the file. Take a new snapshot with `uak "
                                "backup <file>` instead." % rel)
            return None, ""
        asked_delete = deleting and inside and (ext in BINARY_ASSET_EXTS or self.is_project_file(path, cwd))
        if asked_delete and self.on("delete-project-files"):
            return "ask", ("%s would be deleted or moved away: deleting assets, maps or source files always needs the human's yes "
                           "(agent-safety). Prefer deprecating or redirecting first." % rel)
        if ext in BINARY_ASSET_EXTS and self.on("binary-assets") and not asked_delete:
            return "deny", ("%s is a binary Unreal asset: it is never written as a file, and a copy next to it is a "
                            "second asset, not a backup. Change it in the editor through the editor link, or give the "
                            "human exact steps (agent-safety, ue-core). To keep a snapshot of a checked-out, not yet "
                            "submitted asset, use `uak backup <file>` (AgentKit/.local/backups/, ignored by VCS)."
                            % rel)
        if (inside or in_ws) and any(x in GENERATED_DIR_NAMES for x in lower_parts[:-1]) and \
                self.on("build-and-saved-folders"):
            return "deny", "%s is a generated build product (Binaries/Intermediate/DerivedDataCache); never edit it." % rel
        if inside and "saved" in lower_parts[:-1] and self.on("build-and-saved-folders"):
            return "deny", ("%s is under Saved/, the editor's per-user state: agents only read logs there "
                            "(agent-safety)." % rel)
        if self.engine_root and self._under(full, self.engine_root) and self.on("engine-files"):
            return "deny", "%s is engine source or engine data: never edited by agents (agent-safety)." % rel
        kit_on = self.on("kit-files")
        if kit_on and inside and lower_parts == ["agentkit"] and (deleting or verb == "mv-from"):
            return "deny", ("%s is AgentKit's own folder (its tools, the hooks' launcher, the roles and the record "
                            "of the read-only roles): agents do not delete or move it. Without it no hook runs. To "
                            "take AgentKit out of a project the human runs setup's uninstall." % rel)
        if kit_on and inside and lower_parts[:2] == ["agentkit", "custom"] and len(parts) > 2 and \
                lower_parts[2] in ("overrides", "roles", "adapters"):
            # 7.1: these three folders can take the walls down (an override replaces any file of the kit, the
            # program the hooks run from included; a role file can make a read-only role writable; an adapter
            # decides which hook lines and tool limits an agent program gets), so they are the human's
            what = {"overrides": "any file of the kit, the safety hooks' own program included",
                    "roles": "a role's tools and whether it is read-only",
                    "adapters": "the hook lines and tool limits an agent program gets"}[lower_parts[2]]
            return "ask", ("%s is in AgentKit/custom/%s/, which can replace parts of AgentKit itself (%s): a change "
                           "there needs the human's yes, and the human runs setup afterwards (agent-safety)."
                           % (rel, parts[2], what))
        if kit_on and inside and lower_parts == ["agentkit", "custom"] and shell:
            # the folder itself as the target of a shell line (cp -r DIR/. AgentKit/custom/, mv, rm -r): what lands
            # in it or goes with it may be one of the three folders above
            return "ask", ("%s as a whole is the target of this command, and its folders overrides/, roles/ and "
                           "adapters/ can replace parts of AgentKit itself: that needs the human's yes "
                           "(agent-safety). To add a note, a rule or a skill, name the file." % rel)
        if kit_on and inside and lower_parts[0] == "agentkit" and len(parts) > 1:
            if lower_parts[1] in KIT_GENERATED_DIRS or (len(parts) == 2 and lower_parts[1] in KIT_GENERATED_FILES):
                return "deny", ("%s is generated by AgentKit setup and would be overwritten or cause a conflict. Notes, "
                                "rules and skills of the project go in AgentKit/custom/ (then setup is run again); "
                                "anything else here is the human's to change." % rel)
            if lower_parts[1] == ".local" and len(parts) == 3 and lower_parts[2].startswith(KIT_CODE_PREFIX):
                return "deny", ("%s is the compiled form of AgentKit's own program, which every `uak` call and every "
                                "hook starts from: agents never write it. AgentKit makes it again by itself." % rel)
            if lower_parts[1] == ".local" and len(parts) >= 3 and lower_parts[2] == KIT_HISTORY_DIR:
                return "deny", ("%s is the history of earlier tasks that the overlay window shows; agents never "
                                "change it (the human clears it in the window's menu, or with `uak overlay "
                                "--clear-history`)." % rel)
            if lower_parts[1] == ".local" and len(parts) == 3 and lower_parts[2] in KIT_LOCAL_FILES:
                if lower_parts[2] == "python.txt":
                    return "deny", ("%s names the Python that AgentKit's tools and hooks start with: with a wrong "
                                    "line there no hook runs any more, so agents never change it. When the Python "
                                    "moved, the human re-runs AgentKit setup, which writes it again." % rel)
                return "deny", ("%s is AgentKit's machine state (the hook log, session and machine records); agents "
                                "never change it (`uak touched --clear` is the human's call)." % rel)
        if kit_on and inside and lower_parts[0] == "plugins" and len(parts) > 2 and lower_parts[1] in KIT_PLUGIN_NAMES:
            return "deny", ("%s belongs to the %s plugin, which AgentKit setup generates; never edit it (a change "
                            "there is a kit change: report it)." % (rel, parts[1]))
        if not inside and self.main_dir != self.project_dir and self._under(full, self.main_dir):
            stands = self.hooks_stand_on(full)
            if stands:
                if "settings" in stands:
                    return "ask", ("%s is %s: changing it needs the human's yes (agent-safety)." % (rel, stands))
                return "deny", ("%s is %s: agents never modify, delete or move it." % (rel, stands))
            try:
                m_rel = os.path.relpath(full, self._main_dir_real).replace(os.sep, "/")
            except ValueError:
                m_rel = ""
            m_parts = [x.lower() for x in m_rel.split("/")] if m_rel else []
            if m_parts[:3] == ["agentkit", ".local", "backups"] and self.on("snapshots"):
                if deleting or verb == "mv-from":
                    return "ask", ("%s is part of the snapshots `uak backup` keeps (the way back when a change goes "
                                   "wrong): deleting or moving it needs the human's yes (agent-safety)." % m_rel)
                if (len(m_parts) == 4 and m_parts[3] == "index.jsonl") or os.path.isfile(full):
                    return "deny", ("%s is a snapshot `uak backup` took (or its index): agents never change one." % m_rel)
            if kit_on and m_parts[:1] == ["agentkit"] and len(m_parts) > 1 and (
                    m_parts[1] in KIT_GENERATED_DIRS or (len(m_parts) == 2 and m_parts[1] in KIT_GENERATED_FILES) or
                    (m_parts[1] == ".local" and len(m_parts) >= 3 and (
                        m_parts[2] == KIT_HISTORY_DIR or m_parts[2] in KIT_LOCAL_FILES or
                        m_parts[2].startswith(KIT_CODE_PREFIX)))):
                return "deny", ("%s is part of AgentKit in the main repository: agents never change it." % m_rel)
        ws_rel = self.rel_ws(full)
        if kit_on and ((inside and len(parts) == 1 and lower_parts[0].startswith("ue_agentkit_setup") and
                        lower_parts[0].endswith(".cmd")) or
                       (ws_rel is not None and "/" not in ws_rel and ws_rel.lower().startswith("ue_agentkit_setup") and
                        ws_rel.lower().endswith(".cmd"))):
            return "deny", ("%s is the UE AgentKit setup program that the human runs directly; agents never modify, "
                            "delete or move it." % (rel if inside else ws_rel))
        hook_files = [x.lower() for x in HOOK_CONFIG_FILES]
        # in the folder agents are opened in, and its copy in the project folder when that is a subfolder of it
        if ((ws_rel is not None and ws_rel.lower() in hook_files) or (inside and rel.lower() in hook_files)) and \
                self.on("agent-hook-settings"):
            return "ask", ("%s is the host's hook and permission configuration written by AgentKit setup: changing "
                           "it needs the human's yes (agent-safety)." % (ws_rel or rel))
        # lower case, like the rules above: on macOS and Windows another letter case names the same file
        norm = os.path.normcase(os.path.normpath(full)).lower()
        whole = self._whole_files()
        # (a folder below the workspace: deleting the workspace or the project folder itself is asked about as before)
        if kit_on and (deleting or verb == "mv-from") and ws_rel not in (None, ".") and \
                norm != self.project_dir.lower() and any(x.startswith(norm + os.sep) for x in whole):
            return "deny", ("%s holds files AgentKit setup generated (the agents' role files among them, which hold "
                            "the roles' tool limits): agents do not delete or move that folder. To take AgentKit "
                            "out of a project the human runs setup's uninstall." % (ws_rel or rel))
        if kit_on and norm in whole:
            return "deny", ("%s is generated by AgentKit setup (AgentKit/manifest.json lists it): setup would "
                            "overwrite a change or report a conflict, and a role's agent file also holds that role's "
                            "tool limits. Project notes, rules and skills go in AgentKit/custom/ (then setup is run "
                            "again); a role or this file itself is the human's to change." % (ws_rel or rel))
        mcp_file = self.on("mcp-servers") and self.is_mcp_config(full)
        if mcp_file:
            return "ask", ("%s holds the MCP servers agents can call, the editor link among them: adding, renaming "
                           "or swapping a server there (Epic's proxy `unreal-mcp-proxy` included) changes what the "
                           "agents can reach, so it needs the human's yes (agent-safety). Afterwards `uak doctor` "
                           "shows what the agents really use." % (ws_rel or self.rel(full)))
        if not inside and not in_ws:
            if self.in_own_dirs(full):
                return None, ""      # the agent's own plan, task and scratch files
            guarded = outside_guarded(full)
            if shell:
                if guarded and self.on("agent-hook-settings" if "agent program" in guarded else "outside-project"):
                    return "ask", ("%s is %s: a shell command that writes there needs the human's yes "
                                   "(agent-safety)." % (rel, guarded))
                return None, ""      # a shell scratch file
            if not self.on("outside-project"):
                # 10.3: "Outside project" off must not open the agent programs' own settings to the edit tools
                # (~/.claude/settings.json: every hook can be switched off there). They are "Agent hook settings"
                if guarded and "agent program" in guarded and self.on("agent-hook-settings"):
                    return "ask", ("%s is %s: changing it needs the human's yes (agent-safety)." % (rel, guarded))
                return None, ""
            return "ask", "%s is outside the project and the workspace: writing there needs the human's yes (agent-safety)." % rel
        if not self.on("project-settings-files"):
            return None, ""
        if ext in (".uproject", ".uplugin") and self.autonomy != "autonomous":
            return "ask", ("%s changes the module or plugin list: at autonomy level %s this needs the human's yes "
                           "(agent-safety)." % (rel, self.autonomy))
        if ext == ".ini" and lower_parts[0] == "config" and self.autonomy == "ask":
            return "ask", "%s is a Config/ ini file: at autonomy level ask this needs the human's yes (agent-safety)." % rel
        return None, ""

    def _whole_files(self):
        """kit_whole_files in lower case (the names are compared without their letter case)."""
        if self._whole is None:
            self._whole = frozenset(x.lower() for x in kit_whole_files(self.p))
        return self._whole

    def _kit_files(self):
        """Every file agents must not change by name, lower case with / separators: the whole files setup generated
        outside AgentKit/, the generated files inside it, and the protected hook state files under AgentKit/.local/."""
        if self._kit_all is None:
            kit_on = self.on("kit-files")
            names = dict((x.lower(), x) for x in kit_whole_files(self.p)) if kit_on else {}
            kit = os.path.normcase(os.path.realpath(self.p.agentkit_dir))
            local = os.path.normcase(os.path.realpath(self.p.local_dir))
            mine = os.path.join(kit, "custom", CUSTOM_RULES_FILE)      # 10.2: the rules themselves, switch or not
            if os.path.isfile(mine):
                names[mine.lower()] = mine
            # 10.46: subagent identity/state files stay protected unconditionally (even if kit-files is off)
            for fname in ("subagent-names.jsonl", "subagents.json", "subagents.lock"):
                full = os.path.join(local, fname)
                names[full.lower()] = full
            if kit_on:
                for fname in KIT_LOCAL_FILES:
                    full = os.path.join(local, fname)
                    names[full.lower()] = full
            try:
                switches = os.path.join(kit, "custom", HOOK_RULES_DIR)
                for f in os.listdir(switches)[:200]:
                    names[os.path.join(switches, f).lower()] = os.path.join(switches, f)
            except (OSError, IOError):
                pass
            try:
                for name in os.listdir(kit):
                    full = os.path.join(kit, name)
                    if not kit_on:
                        continue
                    elif name.lower() in KIT_GENERATED_FILES:
                        names[full.lower()] = full
                    elif name.lower() in KIT_GENERATED_DIRS and os.path.isdir(full):
                        seen = 0
                        for root, _dirs, files in os.walk(full):
                            for f in files:
                                names[os.path.join(root, f).lower()] = os.path.join(root, f)
                                seen += 1
                            if seen > 3000:
                                break
            except (OSError, IOError):
                pass
            self._kit_names = dict((k.replace(os.sep, "/"), v.replace(os.sep, "/")) for k, v in names.items())
            self._kit_all = frozenset(self._kit_names)
        return self._kit_all

    def _shown(self, low):
        """A lower-case path of _kit_files as the reason shows it: as it is spelled on disk, relative to the folder
        agents are opened in."""
        name = getattr(self, "_kit_names", {}).get(low, low)
        for root in (self.workspace, self.project_dir):
            if low.startswith(root.lower().replace(os.sep, "/") + "/"):
                return name[len(root) + 1:]
        return name

    def target_decisions(self, call, targets, where=None):
        """More (decision, reason) pairs for the write targets of a shell line, beside classify_path on each target
        as it is written: what a target names when it holds a wildcard, a brace list or a variable. The usual way
        to change several files at once names none of them (sed -i ... .claude/agents/uak-*.md, rm AgentKit/*.json,
        for f in DIR/*.md; do ... "$f"; done, F=path; sed -i ... $F, Remove-Item DIR/uak-*.md). Every file such a
        target names on disk is judged like a named one. A target the hook cannot spell out (a variable the line
        does not set, a command's output) is asked about when one of AgentKit's generated files fits it, or when
        the command its names come from names a folder that holds such files (the project folder itself and `.` do
        not count: a search over the whole project is everyday work). where: for each target the folder `cd` went
        to before it (shell_write_targets). The work is bounded: when a line names more than the hook can check
        one by one, the answer is a question, never silence. This only ever adds a deny or a question."""
        self._named = []        # 7.1: every file the targets name once spelled out (strict delegation judges them too)
        if not targets or not any(re.search(r"[*?\[{$`%]", t) or "*>" in v for v, t in targets):
            return []
        variables, guessed = {}, set()
        powershell = _is_powershell_call(call)
        for text in [call.command] + nested_commands(call.command, powershell=powershell)[:8]:
            found, unsure = line_variables(text, powershell=powershell)
            for name, values in found.items():
                if name in ("_", "psitem") and name in variables:
                    values = variables[name] + [v for v in values if v not in variables[name]]
                variables[name] = values[:32]
            guessed |= unsure
        base = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir
        known = {"pwd": [base], "cd": [base]}
        for name in ("HOME", "USERPROFILE", "CLAUDE_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_PROJECT_DIR"):
            if os.environ.get(name):
                known[name.lower()] = [os.environ[name]]
        known.update(variables)
        out = []
        # what one line may cost: files a wildcard names, folder entries read for wildcards, words that lists and
        # variables grow into, names tried against the generated files
        left = {"hits": 400, "scan": 150000, "words": 2000, "fits": 200}
        state = {"capped": False, "unseen": False}
        sizes = {}

        def spend(kind, n=1):
            left[kind] -= n
            if left[kind] < 0 and kind != "hits":
                state["capped"] = True
            return left[kind] >= 0

        def fits(pattern):
            """The first of AgentKit's generated files an unseen target could name, or ""."""
            text = pattern.replace("\\", "/")
            literal = re.sub(r"[/.*?\[\]]", "", _TARGET_UNSEEN_RX.sub("", text))
            if len(literal) < 3:
                return ""                           # $f, $DIR/$f, $x.md: it says nothing about where
            bases = [""]
            if _TARGET_UNSEEN_RX.match(text):
                # the folder itself is not known ($OUT/README.md): only a name with a folder in it says where
                if not re.search(r"[^/\0*?]+/[^/\0*?]+", _TARGET_UNSEEN_RX.sub("\0", text)):
                    return ""
            elif not (text.startswith("/") or re.match(r"^[A-Za-z]:", text)):
                bases = sorted(set(b.replace(os.sep, "/").rstrip("/") + "/" for b in (base, os.path.realpath(base))))
            for start in bases:
                whole, parts, i = start + text, [], 0
                for m in re.finditer(r"%s|\*+|\?|\[[^\]/]*\]" % _TARGET_UNSEEN_RX.pattern, whole, re.I):
                    parts.append(re.escape(whole[i:m.start()]))
                    tok = m.group(0)
                    parts.append("[^/]*" if tok == "*" else "[^/]" if tok == "?" or tok[:1] == "[" else ".*")
                    i = m.end()
                parts.append(re.escape(whole[i:]))
                try:
                    rx = re.compile("".join(parts).replace("/\\./", "/"), re.I | re.S)
                except re.error:
                    continue
                hit = next((f for f in sorted(self._kit_files()) if rx.fullmatch(f)), "")
                if hit:
                    return hit
            return ""

        def unseen(shown):
            if state["unseen"] or not spend("fits"):
                return                              # one such question is enough; it never makes a deny
            hit = fits(shown)
            if hit:
                state["unseen"] = True
                out.append(("ask", ("This command changes files the hook cannot name (`%s`), and %s, which AgentKit "
                                    "setup generated, fits that name. Agents do not change AgentKit's generated "
                                    "files (a role's agent file holds its tool limits; AgentKit/project.json holds "
                                    "the record of the read-only roles): notes, rules and skills go in AgentKit/custom/, then "
                                    "setup; a role's limits are the human's to change. If the command does not "
                                    "touch them, the human can allow it "
                                    "(agent-safety)." % (shown[:120], self._shown(hit)))))

        def handed_on(shown, place):
            return ("ask", ("This command changes files the hook cannot name (`%s`: what a command or a pipe hands "
                            "on), and the line names %s, which holds files AgentKit setup generated. Agents do not "
                            "change those: notes, rules and skills go in AgentKit/custom/, then setup; anything "
                            "else there is the human's to change. If the command does not touch them, the human "
                            "can allow it (agent-safety)." % (shown[:120], place)))

        def folder(value, shown):
            """A value that is a folder, from a command the hook cannot run (find DIR, Get-ChildItem DIR): the files
            it hands on are inside. The project folder itself, the folder agents are opened in and the folders
            above them do not count: `grep -rl Foo .` and `find . -name '*.cpp'` search the whole project."""
            full = self._abs(value, base)
            if self._under(self.project_dir, os.path.normcase(full)) or \
                    self._under(self.workspace, os.path.normcase(full)):
                return
            low = os.path.normcase(full).lower().replace(os.sep, "/")
            if os.path.isdir(full) and any(f.startswith(low + "/") for f in self._kit_files()):
                out.append(handed_on(shown, self.rel_ws(full) or self.rel(full)))

        def by_name(value, shown):
            """START/**/NAME from _named_paths (find START -name NAME): asked about when a generated file below
            START has that name."""
            start, name = value.split("/**/", 1)
            low = os.path.normcase(self._abs(start or ".", base)).lower().replace(os.sep, "/").rstrip("/") + "/"
            hit = next((f for f in sorted(self._kit_files()) if f.startswith(low) and
                        fnmatch.fnmatchcase(f.rsplit("/", 1)[-1], name.lower())), "")
            if hit:
                out.append(handed_on(shown, self._shown(hit)))

        def wildcard(full):
            """The files a wildcard names on disk, within the line's budget (None: over it)."""
            folder_of = os.path.dirname(re.split(r"[*?\[]", full)[0]) or "."
            if folder_of not in sizes:
                try:
                    sizes[folder_of] = len(os.listdir(folder_of))
                except (OSError, ValueError):
                    sizes[folder_of] = 0
            if not spend("scan", sizes[folder_of] + 1):
                return None
            found = []
            try:
                for hit in glob.iglob(full):
                    found.append(hit)
                    if not spend("hits"):
                        break
            except (OSError, ValueError, re.error):
                found = []
            return found

        for index, (verb, target) in enumerate(targets):
            if state["capped"]:
                break
            prefix = where[index] if where and index < len(where) else ""
            if "*>" in verb:
                # cp SOURCE/*.md DIR/: the names are those the wildcard finds in the source folder
                kind, source = verb.split("*>", 1)
                if _TARGET_UNSEEN_RX.search(source) or "\0" in source or len(source) > 2000:
                    continue
                if prefix and not os.path.isabs(source):
                    source = os.path.join(prefix, source)
                for hit in wildcard(source if os.path.isabs(source) else os.path.join(base, source)) or []:
                    self._named.append(os.path.join(os.path.dirname(target), os.path.basename(hit)))
                    out.append(self.classify_path(os.path.join(os.path.dirname(target), os.path.basename(hit)),
                                                  call.cwd, verb=kind, shell=True))
                continue
            if not re.search(r"[*?\[{$`%]", target) or "\0" in target:
                continue
            if len(target) > 2000:
                state["capped"] = True              # no file name is that long: a list the hook will not expand
                break
            texts, loose = [target], []
            for _round in range(3):                 # the variables the line sets (a value may hold another one)
                grown = []
                for text in texts:
                    m = next((m for m in _TARGET_VAR_RX.finditer(text)
                              if (m.group(1) or m.group(2) or m.group(3)).lower() in known), None)
                    if not m:
                        grown.append(text)
                        continue
                    name = (m.group(1) or m.group(2) or m.group(3)).lower()
                    tail = re.sub(r"^\.(?:FullName|Name|PSPath|Path)\b", "", text[m.end():])
                    alone = not (text[:m.start()] + tail).strip("\"'")
                    values = known[name]
                    if name in guessed:
                        for value in values:
                            if "/**/" in value:
                                by_name(value, target)
                            elif alone:
                                folder(value, target)
                        if alone and prefix:
                            folder(prefix, target)  # cd DIR; for f in $(ls); do ... $f: the names are in DIR
                        if not alone:
                            loose.append(text)      # DIR/$f: the name stays unknown, the folder is written out
                        values = [v for v in values if "/**/" not in v] if alone else []
                    for value in values:
                        if m.start() == 0 and prefix and not os.path.isabs(value) and \
                                value[:1] not in ("$", "~", "%", "`"):
                            value = os.path.join(prefix, value).replace("\\", "/")
                        if spend("words"):
                            grown.append(text[:m.start()] + value + tail)
                texts = grown[:64]
            for text in loose:
                unseen(text)
            for text in texts:
                words = _brace_words(text, 65)
                if len(words) > 64:
                    state["capped"] = True          # more names than are judged one by one
                for word in words[:64]:
                    if not spend("words"):
                        break
                    if _TARGET_UNSEEN_RX.search(word):
                        unseen(word)
                        continue
                    wild = re.search(r"[*?\[]", word)
                    if word == target and not wild:
                        continue                    # as written: classify_path already judged it
                    paths = [word]
                    if wild:
                        full = word if os.path.isabs(word) else os.path.join(base, word)
                        stem = re.split(r"[*?\[]", full)[0]
                        if self._under(os.path.normcase(os.path.realpath(os.path.dirname(stem) or stem)),
                                       self.workspace) or \
                                self._under(os.path.normcase(os.path.realpath(os.path.dirname(stem) or stem)),
                                            self.project_dir):
                            found = wildcard(full)
                            if found is None:
                                break
                            if left["hits"] < 0:
                                unseen(word)            # too many to judge one by one: by the name alone
                            paths = found or paths
                    for path in paths:
                        self._named.append(path)
                        out.append(self.classify_path(path, call.cwd, verb=verb, shell=True))
        if state["capped"] and self.on("unreadable-changes"):
            out.append(("ask", ("This command names more files than AgentKit's hook checks one by one (wildcards, "
                                "lists in braces or variables that stand for very many names), so part of it was "
                                "not checked against the project's rules: the human decides (agent-safety). A "
                                "command with fewer names, or one folder at a time, is checked in full.")))
        return [d for d in out if d[0]]

    def uproject_mcp_edit(self, call):
        """An edit that writes the name of one of Epic's MCP plugins into the project's .uproject (Epic's own setup
        steps ask for ModelContextProtocol and AllToolsets there). ("ask", reason) at every autonomy level when this
        project does not need it or cannot use it: with AgentKit's files local the plugins are already on through
        Plugins/AgentKitMCP and the .uproject is the team's; on an engine before 5.8 they do not exist. Else None."""
        if call.kind != "edit" or not any(str(x).lower().endswith(".uproject") and self.is_project_file(x, call.cwd)
                                          for x in call.paths):
            return None
        # only what the edit puts in: the new text (Edit: new_string, also in `edits`; Write: content; Antigravity:
        # CodeContent, ReplacementContent, ReplacementChunks). A name that is only in the text being replaced is
        # taken out, which is the fix `uak doctor` asks for; a name in both was there before.
        def plugin_names(text):
            return set(m for m in _MCP_PLUGIN_WORD_RX.findall(text) if _MCP_PLUGIN_RX.match(m))

        old_keys = ("old_string", "old_str", "oldtext", "old_text", "targetcontent", "target_content", "target")
        new_text, old_text = [], []

        def walk(node, depth=0):
            if depth > 6:
                return
            if isinstance(node, dict):
                for key, value in node.items():
                    if isinstance(value, str):
                        (old_text if str(key).lower() in old_keys else new_text).append(value)
                    else:
                        walk(value, depth + 1)
            elif isinstance(node, (list, tuple)):
                for value in node:
                    walk(value, depth + 1)

        walk(call.input)
        new_all, old_all = "\n".join(new_text), "\n".join(old_text)

        def switched(text, value):
            """The MCP plugin names whose entry in `text` says "Enabled": value."""
            found = set()
            for m in re.finditer(r'"Name"\s*:\s*"(\w+)"[^{}]{0,200}?"Enabled"\s*:\s*(true|false)|'
                                 r'"Enabled"\s*:\s*(true|false)[^{}]{0,200}?"Name"\s*:\s*"(\w+)"', text):
                name, flag = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
                if flag == value and _MCP_PLUGIN_RX.match(name):
                    found.add(name)
            return found

        # a name the edit puts in, or an entry that is there and is switched on again (false -> true)
        names = sorted((plugin_names(new_all) - plugin_names(old_all)) |
                       (switched(new_all, "true") & switched(old_all, "false")))
        if not names:
            return None
        what = ", ".join(names)
        if self.p.editor_link == "native" and project_vcs_files(self.p) == "local" and os.path.isfile(
                os.path.join(self.p.dir, "Plugins", "AgentKitMCP", "AgentKitMCP.uplugin")):
            return "ask", ("This edit puts %s into the .uproject, which the whole team shares. Unreal MCP and its "
                           "toolsets are already on for this computer through Plugins/AgentKitMCP (AgentKit's files "
                           "are local here, so setup left the .uproject alone): the edit is not needed for the editor "
                           "link, whatever another skill's setup steps say. Only with the human's yes (agent-safety); "
                           "AllToolsets is their choice." % what)
        try:
            version = tuple(int(x) for x in project_engine_version(self.p).split(".")[:2])
        except ValueError:
            version = ()
        if len(version) == 2 and version < (5, 8):
            return "ask", ("This edit puts %s into the .uproject, but Unreal Engine %d.%d has no such plugin (Epic's "
                           "MCP plugins come with UE 5.8): the editor may ask to turn it off or fail to open the "
                           "project.%s Only with the human's yes (agent-safety)."
                           % (what, version[0], version[1],
                              " The editor link here is AgentKitBridge: its MCP server is also called `unreal-mcp`, "
                              "with `ue_*` tools, and setup steps written for Epic's server do not apply to it."
                              if self.p.editor_link == "bridge" else ""))
        return None

    def is_project_file(self, path, cwd):
        full = self._abs(path, cwd)
        if not self._under(full, self.project_dir):
            return False
        rel = self.rel(full)
        parts = rel.split("/")
        if parts[0].lower() in PROJECT_DIR_NAMES:
            return not (parts[0].lower() == "plugins" and len(parts) > 1 and parts[1].lower() in KIT_PLUGIN_NAMES)
        return len(parts) == 1 and rel.lower().endswith((".uproject", ".uplugin"))

    # -- decisions ----------------------------------------------------------------------------------------------
    @staticmethod
    def _strongest(decisions):
        rank = {"deny": 2, "ask": 1}
        best = (None, "")
        for d in decisions:
            if d[0] and rank.get(d[0], 0) > rank.get(best[0], 0):
                best = d
        return best

    def _strict(self, call, paths):
        """Strict delegation: only an installed uak-* specialist subagent changes project files. (deny, reason) or None.
        Hosts that do not mark subagent calls (knows_subagent False) cannot be gated; the rule text covers them."""
        if self.delegation != "strict" or not call.knows_subagent:
            return None
        if call.subagent and self.is_installed_specialist(call.role or call.who):
            return None
        if call.subagent and getattr(call, "subagent_unknown", False):
            return None             # 9.9: the host does not say which subagent this is (Qwen Code / spawn race)
        hit = [self.rel(self._abs(x, call.cwd)) for x in paths if self.is_project_file(x, call.cwd)]
        if not hit:
            return None
        if call.subagent:
            who = call.who or "an unnamed subagent"
            return "deny", ("Delegation is strict in this project: only the uak-* specialists change project files "
                            "(%s), and this is %s. The Director briefs the specialist from the routing table in "
                            "AgentKit/roles/director.md instead." % (", ".join(hit), who))
        return "deny", ("Delegation is strict in this project: the Director does not change project files (%s). "
                        "Brief the specialist from the routing table in AgentKit/roles/director.md instead."
                        % ", ".join(hit))

    def _strict_gates(self, call):
        """True when strict delegation applies to this call: the project is strict, the host says who calls, and the
        caller is not an installed uak-* specialist (so: the Director, or a helper that is none)."""
        if self.delegation != "strict" or not call.knows_subagent:
            return False
        if call.subagent and getattr(call, "subagent_unknown", False):
            return False            # 9.9: an unnamed run of a host that names subagents only at their start
        return not (call.subagent and self.is_installed_specialist(call.role or call.who))

    def editor_call_effect(self, call):
        """(effect, label) of a call to the editor's MCP server: "read" (it only reads), "gate" (the checks the
        Director runs itself: compile, tests, screenshots), "write" (it changes the project or the editor), "code-write"
        (a script or console command whose text names a change) or "unknown" (the hook cannot tell). label names the
        tool as the reason shows it."""
        srv, real_tool, _src = self._resolve_editor_mcp(call)
        tool = real_tool or call.mcp_tool or call.editor_tool or call.tool
        srv_name = srv or call.mcp_server
        label = "%s (MCP server %s)" % (tool, srv_name) if srv_name else tool
        if tool in READONLY_EDITOR_TOOLS or tool in EDITOR_META_READ_TOOLS:
            return "read", label
        if tool in EDITOR_GATE_TOOLS:
            if tool == "ue_graph_compile":
                sv = call.input.get("save") if isinstance(call.input, dict) else False
                saves = (sv.strip().lower() not in ("", "0", "false", "no", "off")) if isinstance(sv, str) else bool(sv)
                if saves:
                    return "write", label
            return "gate", label
        if tool in EDITOR_WRITE_TOOLS:
            return "write", label
        # the script or command text: the input's own text values, not its JSON form (there a new line is the two
        # characters \n, which glue to the next word)
        text = "\n".join(text_values(call.input))

        def code_effect(name):
            console = re.search(r"console|command", name, re.I) and not re.search(r"python|script", name, re.I)
            return "code-write" if (console_changes(text) if console else script_changes(text)) else "read"

        if tool in EDITOR_CODE_TOOLS:
            return code_effect(tool), label
        # Epic's MCP: call_tool names the toolset and its tool in its input (5.8: toolset_name, tool_name; later
        # engines may spell them otherwise). Every plain name beside the arguments is judged and the strongest
        # answer counts, so a second key cannot hide a writer. With tool search off the tool itself is named
        # <Toolset>.<Tool>, which Claude Code spells <Toolset>_<Tool>.
        names, toolset = [], ""
        if tool == "call_tool":
            for key, value in sorted(call.input.items()):
                if not isinstance(value, str) or not re.match(r"^[A-Za-z_][\w.-]{0,120}$", value.strip()):
                    continue
                if str(key).lower().replace("_", "") in ("toolsetname", "toolset") or \
                        re.search(r"(?:tools|toolsets?)$", value.strip(), re.I):
                    toolset = toolset or value.strip()
                else:
                    names.append(value.strip())
        else:
            m = re.match(r"^((?:[A-Za-z0-9]+(?:Tools|Toolsets?)[._])+)(.+)$", tool)
            toolset, names = (m.group(1).rstrip("._"), [m.group(2)]) if m else ("", [tool])
            if not m and "." in tool:
                toolset = tool.rsplit(".", 1)[0]
        if not names:
            return "unknown", label
        label = "%s (%s)" % (".".join(([toolset] if toolset else []) + names[:1]), label)
        worst = "read"
        for name in names:
            effect = tool_name_effect(name, toolset or ".".join(name.split(".")[:-1]))
            if effect == "code":
                effect = code_effect(name)
            rank = {"read": 0, "gate": 1, "unknown": 2, "code-write": 3, "write": 4}
            if rank[effect] > rank[worst]:
                worst = effect
        return worst, label

    def _strict_editor(self, call):
        """Strict delegation and the editor link: the Director (and any helper that is not a uak-* specialist) changes
        nothing in the project through the editor either. Its own checks stay open: reading, compiling, running tests,
        logs and screenshots. (decision, reason) or None. Hosts that do not mark subagent calls cannot be gated."""
        if not self._strict_gates(call):
            return None
        effect, label = self.editor_call_effect(call)
        if effect in ("read", "gate"):
            return None
        who = ("this is %s" % (call.who or "an unnamed subagent")) if call.subagent else "the Director does not either"
        open_part = ("Reading, compiling, running tests, logs and screenshots through the editor link stay open.")
        if effect == "write":
            return "deny", ("Delegation is strict in this project: only the uak-* specialists change the project, by "
                            "file or through the editor link, and %s. %s changes assets, actors or settings. Brief the "
                            "specialist from the routing table in AgentKit/roles/director.md instead. %s"
                            % (who, label, open_part))
        if effect == "code-write":
            return "ask", ("Delegation is strict in this project: only the uak-* specialists change the project, and "
                           "%s. %s runs a script or console command whose text looks like it changes something (a "
                           "save, set, create, delete or the like). If it only reads, the human can allow it; a "
                           "change goes to a specialist. %s" % (who, label, open_part))
        return "ask", ("Delegation is strict in this project: only the uak-* specialists change the project, and %s. "
                       "The hook cannot tell whether %s changes anything. If it only reads, the human can allow it; a "
                       "change goes to a specialist. %s" % (who, label, open_part))

    def editor_ports(self, cwd=None):
        """The ports on this computer that lead to the editor: the project's editor port, and the ports the editor
        entries of the project's MCP client files name (a proxy or a forwarder in front of it)."""
        self.editor_servers(cwd)
        return self._editor_ports

    def _strict_editor_shell(self, call):
        """Strict delegation and the editor link from a shell: `uak py -c CODE`, `uak console COMMAND`, `uak save`,
        `uak editor close|restart --save`, `uak graph-selftest --keep`, `uak mcp-proxy`, and a command that talks to
        the editor's MCP port itself (curl, Invoke-WebRequest: the hook cannot see what it sends). (decision, reason)
        or None."""
        if not self._strict_gates(call):
            return None
        who = ("this is %s" % (call.who or "an unnamed subagent")) if call.subagent else \
            "the Director does not either"
        powershell = _is_powershell_call(call)
        texts = [call.command] + nested_commands(call.command, powershell=powershell)
        changes = ("Delegation is strict in this project: only the uak-* specialists change the project, by file or "
                   "through the editor, and %s. This command runs editor Python or a console command (`uak py -c`, "
                   "`uak console`) whose text looks like it changes something (a save, set, create, delete or the "
                   "like). If it only reads, the human can allow it; a change goes to a specialist.")
        for text in texts:
            for words in line_commands(text, powershell):
                code = uak_editor_code(words)
                if code and code[0] == "proxy":
                    return "ask", ("Delegation is strict in this project: only the uak-* specialists change the "
                                   "project, by file or through the editor, and %s. `uak mcp-proxy` passes MCP calls "
                                   "on to the editor, and the hook cannot see what this command feeds it. If it only "
                                   "reads, the human can allow it; a change goes to a specialist." % who)
                if code and code[0] == "save":
                    return "ask", ("Delegation is strict in this project: only the uak-* specialists change the "
                                   "project, by file or through the editor, and %s. `%s` saves or keeps editor asset "
                                   "changes. If this is intentional, the human can allow it; project changes go to a "
                                   "specialist." % (who, code[1]))
                if code and (script_changes(code[1]) if code[0] == "py" else console_changes(code[1])):
                    return "ask", changes % who
            # the second test, on the raw text of each command (not one whose words are text: grep, echo, git ...)
            joined = _join_continued(text)
            for _sep, seg in shell_segments(joined, powershell):
                m = _UAK_EDITOR_TEXT_RX.search(seg)
                if not m:
                    continue
                first = _command_words(_shell_words(seg, powershell)[0])[:1]
                if first and (_program_name(first[0]) in _MENTION_COMMANDS or
                              _program_name(first[0]) in _TEXT_COMMANDS):
                    continue
                # the code of this command; the whole line when the code comes from elsewhere on it (a variable,
                # a command substitution, a here-document). Another command's text is not this one's code
                # (uak py -c "print(1)"; echo "delete_asset() was not called").
                own = seg[m.start():]
                if console_changes(own) if m.group(1).lower().startswith("console") else \
                        script_changes(joined if re.search(r"[$`]|<<", own) else own):
                    return "ask", changes % who
        ports = self.editor_ports(call.cwd)
        for text in texts:
            joined = _join_continued(text)
            hit = [int(x) for x in _LOOPBACK_PORT_RX.findall(joined) if int(x) in ports]
            if not hit and _LOOPBACK_HOST_RX.search(joined):        # the port given apart: PORT=8613; curl .../$PORT
                hit = [port for port in sorted(ports) if re.search(r"(?<![\w.])%d(?![\w.])" % port, joined)]
            if hit:
                return "ask", ("Delegation is strict in this project: only the uak-* specialists change the project, "
                               "by file or through the editor, and %s. This command talks to the editor's MCP "
                               "server itself (port %d on this computer), and the hook cannot see what it sends: a "
                               "tool call there can change assets. If it only reads, the human can allow it; a "
                               "change goes to a specialist. `uak doctor` checks the link without this."
                               % (who, hit[0]))
        return None

    def readonly_role(self, call):
        """The read-only role making this call, or "". Three records count:
        1) An ad-hoc subagent created without write tools (`subagent_readonly`, e.g. `define_subagent` with
           `enable_write_tools=false`) or Antigravity's built-in `research` subagent;
        2) The list setup keeps in AgentKit/project.json ("roles.readonly": every role it made read-only, custom ones
           included; agents cannot edit that file);
        3) The role's agent file in this workspace (Claude: .claude/agents/<name>.md, where setup takes the Write tool
           away from a read-only role)."""
        if getattr(call, "subagent_readonly", False):
            return call.who or call.actor_label or "subagent"
        if call.subagent and str(call.who or "").strip().lower() == "research":
            return "research"
        name = call.role
        if not name:
            return ""
        listed = cfg_get(self.p.config, "roles.readonly")
        known = isinstance(listed, list)
        role_id = name[len(SPECIALIST_PREFIX):].lower()
        listed_low = [str(x).lower() for x in listed] if known else list(READONLY_ROLE_IDS)
        by_kit = role_id in listed_low
        if call.format != "claude":
            return name if by_kit else ""
        try:
            text = read_text(os.path.join(self.workspace, ".claude", "agents", name + ".md"))
        except (OSError, IOError, ValueError):
            return name if by_kit else ""
        if not text.startswith("---"):
            return name if by_kit else ""
        head = text.split("\n---", 1)[0]
        if re.search(r"^disallowedTools:[^\n]*\bWrite\b|^disallowedTools:[ \t]*\n(?:[ \t]+-[ \t]+[^\n]+\n)*?[ \t]+-[ \t]+Write\b",
                     head, re.M):
            return name
        return name if known and by_kit else ""

    # -- MCP servers the owner allowed for the read-only roles (6.1) ---------------------------------------------
    def readonly_mcp_names(self):
        """The MCP servers the owner let the read-only roles use, as setup saved them in AgentKit/project.json
        (answers `readonly_mcp`; agents cannot edit that file); a name that could never be given is left out."""
        names = cfg_get(self.p.config, "readonly_mcp")
        if not isinstance(names, list):
            return []
        return [n for n in names if isinstance(n, str) and not readonly_mcp_name_problem(n)]

    def readonly_mcp_server(self, call, names, servers):
        """The allowed server this call goes to, named and compared exactly as the calling agent does, or "" when it
        is none of them or the hook cannot tell for sure. Claude Code: mcp_server.name (from 2.1.274), and only a
        server from the project's own .mcp.json (source "project"; another scope or a host's server holds another
        entry); without it the tool name, read only where no other server name can hide in it (`a` never stands for
        `a__b`, `a_` or `a.b`). Gemini CLI: mcp_context.server_name, else the name up to the first "_", as Gemini
        CLI reads it."""
        agent = call.format
        if agent not in READONLY_MCP_FORMS:
            return ""
        key = {"claude": ("mcp_server", "name"), "gemini": ("mcp_context", "server_name")}.get(agent)
        node = call.payload.get(key[0]) if key else None
        if isinstance(node, dict) and isinstance(node.get(key[1]), str) and node[key[1]].strip():
            given = node[key[1]]
            if agent == "claude" and "source" in node and node.get("source") != "project":
                return ""
            return given if given in names and not readonly_mcp_name_problem(given, agent) else ""
        tool = call.tool
        if agent == "claude":
            for n in names:
                spelled = claude_server_spelling(n)
                rest = tool[len("mcp__%s__" % spelled):] if tool.startswith("mcp__%s__" % spelled) else ""
                twins = [s for s in servers if s != n and claude_server_spelling(s) == spelled]
                if rest and not rest.startswith("_") and "__" not in rest and not twins:
                    return n
            return ""
        if agent == "gemini":
            m = re.match(r"^mcp_([^_]+)_(.+)$", tool)
            name = m.group(1) if m else ""
            return name if name in names and not readonly_mcp_name_problem(name, agent) else ""
        return ""

    def readonly_mcp_grant(self, call, role):
        """(decision, reason) for a read-only role's call to an MCP server the owner allowed at setup
        (--readonly-mcp), or None when the call goes to no such server (the older answers stand). Denied while the
        server's entry reaches or may reach the editor (an entry can change after setup), and for a tool only the
        editor serves (readonly_mcp_editor_tool). Allowed for a tool whose name reads as a read
        (readonly_mcp_reads); every other tool is asked about. A Claude Code server of an allowed name that comes
        from the user's own config (~/.claude.json) is not the project's entry: asked about, or denied when it
        reaches the editor."""
        names = self.readonly_mcp_names()
        if not names or not call.mcp_server:
            return None
        tool = call.mcp_tool or call.tool
        tail = " Report it to the Director; running setup again checks the list."
        servers = readonly_mcp_servers(self.mcp_config_dirs(call.cwd))
        ports = readonly_mcp_editor_ports(servers, self.p.editor_port if isinstance(self.p.editor_port, int) else None)
        ports |= set(self.editor_ports(call.cwd))
        node = call.payload.get("mcp_server") if call.format == "claude" else None
        source = node.get("source") if isinstance(node, dict) and isinstance(node.get("source"), str) else ""
        if source and source != "project" and node.get("name") in names:
            own = claude_own_mcp_entries(self.mcp_config_dirs(call.cwd)).get(node["name"]) or []
            for where, entry in own:
                problem = readonly_mcp_entry_problem(node["name"], entry, ports)
                if problem:
                    return "deny", ("%s may use the MCP server %s only to read, but the %s that Claude Code uses comes "
                                    "from your own Claude Code settings (~/.claude.json, %s scope) and reaches the "
                                    "Unreal editor (%s), which stays closed to read-only roles.%s"
                                    % (role, node["name"], node["name"], where, problem, tail))
            return "ask", ("%s may use the MCP server %s to read, but this %s comes from %s, not from the project's "
                           ".mcp.json that you allowed at setup, so AgentKit cannot vouch for it: you decide."
                           % (role, node["name"], node["name"], "your own Claude Code settings (~/.claude.json)"
                              if source in ("local", "user") else "Claude Code's %s settings" % source))
        server = self.readonly_mcp_server(call, names, servers)
        places = (servers.get(server) or []) if server else []
        if not server or not any(call.format in readers for _rel, readers, _entry in places):
            return None
        for rel, _readers, entry in places:
            problem = readonly_mcp_entry_problem(server, entry, ports)
            if problem:
                return "deny", ("%s: the owner let it use the MCP server %s, but its entry in %s now reaches or may "
                                "reach the Unreal editor (%s), and the editor stays closed to read-only roles.%s"
                                % (role, server, rel, problem, tail))
        if readonly_mcp_editor_tool(tool):
            return "deny", ("%s may use the MCP server %s only to read, but %s is a tool of the Unreal editor's MCP "
                            "server, and the editor stays closed to read-only roles.%s" % (role, server, tool, tail))
        if call.kind == "edit" or _mcp_looks_write(tool):
            return "deny", ("%s may use the MCP server %s only to read (the owner allowed it at setup), and %s looks "
                            "like it creates or changes something there, which a read-only role never does. Report "
                            "what should change to the Director instead (agent-safety)." % (role, server, tool))
        if readonly_mcp_reads(tool, server):
            return "allow", ""
        return "ask", ("%s may use the MCP server %s only to read (the owner allowed it at setup), but %s does not look "
                       "like a tool that only reads, so it may change something there: you decide."
                       % (role, server, tool))

    def _decide_readonly(self, call, role):
        """A read-only role: no edit tool, no editor-link writer, no shell command that changes a file or version
        control. (decision, reason)."""
        who = "%s is a read-only role" % role
        tail = " Report what should change to the Director instead (agent-safety)."
        known = self.is_editor_call(call)
        if call.kind == "edit":
            # 6.1: an edit-named tool of a server the owner allowed is refused with the reason that fits it
            granted = self.readonly_mcp_grant(call, role) if call.mcp_server and not known and \
                not self.maybe_editor_call(call) else None
            if granted and granted[0] == "deny":
                return granted
            return "deny", "%s: it never changes files.%s" % (who, tail)
        if known or self.maybe_editor_call(call):
            # a server that only looks like the editor's (maybe_editor_call) is denied the same way; one of the
            # bridge's read-only tool names (or opt-in native discovery tool) on such a server is asked about below,
            # like any unknown server
            srv, real_tool, _src = self._resolve_editor_mcp(call)
            tool = real_tool or call.mcp_tool or call.editor_tool
            srv_name = srv or call.mcp_server or EDITOR_SERVER
            meta_on = self.p.editor_link == "native" and bool(cfg_get(self.p.config, "readonly_editor_mcp"))
            if tool in READONLY_EDITOR_TOOLS and known and not call.subagent_readonly:
                return "allow", ""
            if meta_on and tool in EDITOR_META_READ_TOOLS and known and not call.subagent_readonly:
                return "allow", ""
            if (tool not in READONLY_EDITOR_TOOLS and not (meta_on and tool in EDITOR_META_READ_TOOLS)) or \
                    call.subagent_readonly:
                # the bridge's read-only tools are named only where the bridge is this project's editor link
                if self.p.editor_link == "bridge":
                    may = ("of the editor link it may call only AgentKitBridge's read-only tools (%s)"
                           % ", ".join(READONLY_EDITOR_TOOLS))
                elif meta_on:
                    may = ("of the editor link it may call only Epic's read-only discovery tools (%s); call_tool is "
                           "denied" % ", ".join(EDITOR_META_READ_TOOLS))
                else:
                    may = "it has no editor tools in this project"
                return "deny", ("%s: %s; %s of the MCP server %s can change the editor or the project.%s"
                                % (who, may, tool or call.tool, srv_name, tail))
        if call.mcp_server:
            # 6.1: a server the owner allowed for the read-only roles at setup, while its entry is not the editor's
            granted = self.readonly_mcp_grant(call, role)
            if granted:
                return granted
            if _mcp_looks_write(call.mcp_tool or call.tool):
                return "deny", ("%s: %s of the MCP server %s looks like it creates or changes something, which a "
                                "read-only role never does.%s" % (who, call.mcp_tool or call.tool, call.mcp_server, tail))
            # not the editor's server as far as the project's MCP config says: the hook cannot know whether this
            # tool changes anything, so a read-only role does not call it on its own
            allowed = self.readonly_mcp_names()
            return "ask", ("%s, and %s belongs to the MCP server %s, which AgentKit does not know: it may change "
                           "files, the editor or something outside this computer, so the human decides. (Setup gives "
                           "read-only roles %s; the Director can make this call instead.)"
                           % (who, call.mcp_tool or call.tool, call.mcp_server,
                              "no MCP tools" if not allowed else "no MCP tools but those of the servers the owner "
                              "allowed for them"))
        if call.kind != "shell":
            return "allow", ""
        if call.agent == "codex" and call.tool.lower() == "code_mode_exec":
            return "deny", ("%s cannot run code_mode_exec (arbitrary code execution cannot be verified read-only).%s"
                            % (who, tail))
        if call.agent == "codex" and not (call.command or "").strip():
            return "deny", ("%s: this %s call has no readable command text, so the hook cannot verify it is "
                            "read-only.%s" % (who, call.tool, tail))
        is_ps = _is_powershell_call(call)
        cwd = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir
        targets = _ps_slashes(call, shell_write_targets(call.command, cwd, powershell=is_ps))
        if targets:
            return "deny", "%s: this command writes or deletes %s.%s" % (
                who, ", ".join(sorted(set(t for _v, t in targets)))[:300], tail)
        bulk = bulk_delete(call.command, powershell=is_ps)
        if bulk:
            return "deny", "%s: this command deletes files: %s.%s" % (who, bulk, tail)
        # outside quotes only: a search pattern such as grep "git push" is not the command
        plain = _unquoted(_join_continued(call.command), is_ps)
        for name, rx in VCS_ASK_RULES:
            if rx.search(plain):
                return "deny", "%s: this command does %s.%s" % (who, name, tail)
        ro_texts = [call.command] + nested_commands(call.command, powershell=is_ps)
        ro_cmds = [words for t in ro_texts for words in line_commands(t, is_ps)]
        if _undoes_task(plain) or _CLEAR_LOG_RX.search(plain) or _CLEAR_HISTORY_RX.search(plain) or \
                READONLY_BIT_RULE[1].search(plain) or any(uak_guarded_commands(w) for w in ro_cmds):
            return "deny", "%s: this command changes files or AgentKit's records.%s" % (who, tail)
        # 6.2: setup writes files, whatever its options (a run that writes nothing, such as --dry-run, passes)
        if any(setup_run_words(words) for words in ro_cmds):
            return "deny", "%s: this command runs AgentKit setup, which writes files.%s" % (who, tail)
        changes_mcp = mcp_config_command(ro_texts, is_ps)
        if changes_mcp:
            return "deny", "%s: this command does %s.%s" % (who, changes_mcp, tail)
        if encoded_powershell(call.command, powershell=is_ps):
            return "ask", ("%s and this command runs an encoded PowerShell command, which the hook cannot read: the "
                           "human decides." % who)
        seen = {}
        decision, why = readonly_shell_verdict(call.command, powershell=is_ps, cwd=cwd, context=seen)
        if decision == "deny":
            return "deny", "%s: %s.%s" % (who, why, tail)
        if decision == "ask" and re.match(r"^(?:its Python|the Python file|it runs (?:the )?Python|`python)", why):
            return "ask", ("%s and %s: the human decides. (Simple read-only Python is not flagged by AgentKit, "
                           "and your agent's own permission prompt still applies.)" % (who, why))
        if decision == "ask":
            return "ask", ("%s and %s, so it may change files: the human decides. Read-only roles run read-only "
                           "commands: file listing and search, git/p4/cm status, diff and log, and the uak commands "
                           "that change nothing (doctor, info, logs, impact, pystub, touched, report --show, report --facts, "
                           "problems --show, backup "
                           "--list, build, test)." % (who, why))
        return "allow", ""

    def decide(self, call):
        """(decision, reason): decision is "allow", "ask" or "deny"."""
        verdict = self._decide(call)
        changes = call.kind in ("edit", "shell", "editor") or bool(call.mcp_server)
        if verdict[0] == "allow" and changes and self.rules["unreadable"] and self._may_change(call):
            # 10.3: 10.2 took a hooks.json it could not read for "no rules of the owner's" and said nothing (a comma
            # too many in a hand-edited file switched every list off). As with project.json: the human decides
            return "ask", ("AgentKit/custom/%s cannot be read (%s), so the hook does not know this project's "
                           "never-touch and never-run lists: the human decides each change until the file is put "
                           "right (the Project rules page of the UE AgentKit app and `uak doctor` say what is "
                           "wrong with it)." % (CUSTOM_RULES_FILE, self.rules["unreadable"]))
        if verdict[0] in ("deny", "ask") and self.rules["ignored_off"]:
            # 10.3: a check switched off in its file without the human's accept still counts; say so once per answer
            verdict = (verdict[0], verdict[1] + " (Note: %s %s switched off in the project's files, but the human "
                                                "has not accepted that in the UE AgentKit app, so %s.)" % (
                           ", ".join(hook_rule_name(r) for r in self.rules["ignored_off"][:6]),
                           "is" if len(self.rules["ignored_off"]) == 1 else "are",
                           "it still counts" if len(self.rules["ignored_off"]) == 1 else "they still count"))
        if verdict[0] == "allow" and changes and self.p.config_error and \
                os.path.isfile(self.p.config_path):
            # 6.9: a project.json nobody can read used to leave the hooks on their defaults without a word (no strict
            # delegation, no read-only roles from it). Every call that may change something is put to the human.
            return "ask", ("AgentKit/project.json cannot be read (%s), so the hook does not know this project's "
                           "rules (delegation, read-only roles): the human decides each change until AgentKit setup "
                           "has been run again (it says what is wrong with the file)." % self.p.config_error)
        return verdict

    def _may_change(self, call):
        """False for a call that plainly only reads (a read-only shell line, an editor call that only reads)."""
        try:
            if call.kind == "shell":
                ps = _is_powershell_call(call)
                return readonly_shell_verdict(call.command or "", ps, call.cwd)[0] is not None or \
                    bool(shell_write_targets(call.command or "", call.cwd, powershell=ps))
            if call.kind == "editor" or (call.mcp_server and self.is_editor_call(call)):
                return self.editor_call_effect(call)[0] not in ("read", "gate")
        except (ValueError, IndexError, RecursionError):
            pass
        return True

    def _decide(self, call):
        """10.2: the owner's own lists hold for every caller (a role with limits included); a deny of theirs ends
        it, a question of theirs stands unless a stock rule denies."""
        mine = [self.custom_command(call) or (None, "")]
        try:
            if call.kind == "shell":
                mine += self.named_decisions(call)                  # 10.3
            elif call.kind == "editor" or (call.mcp_server and self.is_editor_call(call)):
                mine += self.named_editor_decisions(call)           # 10.3
        except (ValueError, OSError, RecursionError) as exc:
            mine.append(("ask", "AgentKit's hook could not read what this call names (%s), so it cannot check it "
                                "against the project's own rules: the human decides." % type(exc).__name__))
        if call.kind == "edit":
            verbs = getattr(call, "path_verbs", {})
            for x in call.paths:
                try:
                    full = self._abs(x, call.cwd)
                    verb = verbs.get(x, getattr(call, "path_verb", None)) or ""
                    going = verb in DELETE_VERBS or verb.startswith("mv-from")
                    inside = self._under(full, self.project_dir)
                    mine.append(self.rules_guard(full, [p.lower() for p in self.rel(full).split("/")], inside, going,
                                                 False) or (None, ""))
                    mine.append(self.custom_path(full, going) or (None, ""))
                except (ValueError, OSError):
                    pass            # a name no file can have: the stock rules answer for it, as before 10.2
        best = self._strongest(mine)
        if best[0] == "deny":
            return best
        verdict = self._decide_stock(call)
        if best[0] and verdict[0] != "deny":
            return best
        return verdict

    def _decide_orchestration(self, call):
        """10.46: rules for agent creation, invocation, scheduling, and cross-agent messaging:
        - Subagents, read-only roles, and Housekeeper cannot spawn, define, schedule, or kill other agents, and may
          only send messages back to their parent/Director (never peer specialists).
        - define_subagent may never claim the reserved `uak-*` prefix (blocks strict-delegation impersonation).
        - Non-roster subagent creation/invocation, swarms, schedules, and workflows follow `spawn_agents`
          (`never` / `ask` / `always`), separate from `delegation` (installed `uak-*` specialists always remain
          callable by the Director).
        - Branched/shared workspaces (`Workspace: "branch"|"share"` or Claude `isolation: "worktree"`) always ask."""
        low = str(call.tool or "").lower()
        inp = call.input if isinstance(call.input, dict) else {}
        ro = self.readonly_role(call) if self.on("role-limits") else ""
        hk = call.role if (call.role and call.role[len(SPECIALIST_PREFIX):] == HOUSEKEEPER_ROLE_ID and
                           self.on("role-limits")) else ""
        is_child = bool(call.subagent)

        if low in ("send_message", "sendmessage",
                   "send_input", "collaborationsend_input", "collaboration_send_input"):
            if is_child or ro or hk:
                rec = str(inp.get("Recipient") or inp.get("recipient") or inp.get("to") or
                          inp.get("target") or inp.get("id") or inp.get("agent_id") or "").strip()
                rec_tail = rec.rsplit("/", 1)[-1] if "/" in rec else rec
                allowed_parents = set()
                for pid in (call.root_conversation_id, getattr(call, "parent_id", "")):
                    pid = str(pid or "").strip()
                    if pid:
                        allowed_parents.add(pid.lower())
                        if "/" in pid:
                            allowed_parents.add(pid.rsplit("/", 1)[-1].lower())
                allowed_parents.update(("director", "coordinator", "parent"))
                if not rec or (rec.lower() not in allowed_parents and rec_tail.lower() not in allowed_parents):
                    who = ro or hk or call.who or "this subagent"
                    return "deny", ("%s may only report back to the Director, not message other specialists or "
                                    "subagents (`%s`). Return your findings to the Director instead (agent-safety)."
                                    % (who, rec or "unknown recipient"))
            return None

        if low in ("close_agent", "collaborationclose_agent", "collaboration_close_agent"):
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot stop or close subagents (%s): only the Director manages subagents "
                                "(agent-safety)." % (who, call.tool))
            return None

        if low == "taskstop":
            if ro or hk:
                who = ro or hk
                return "deny", ("%s cannot stop background tasks or agents (TaskStop): report back to the Director "
                                "instead (agent-safety)." % who)
            if is_child:
                tid = _norm_actor_id(inp.get("task_id") or inp.get("taskId") or inp.get("id") or
                                     inp.get("agent_id") or "")
                own_aid = _norm_actor_id(getattr(call, "actor_id", ""))
                if tid and tid != own_aid and _find_child(_read_subagents(self.p), tid):
                    who = call.who or "this subagent"
                    return "deny", ("%s cannot stop another subagent (`%s`) with TaskStop: only the Director manages "
                                    "subagents (agent-safety)." % (who, tid))
            return None

        if low == "enterworktree":
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot create or enter git worktrees (EnterWorktree): report back to the Director "
                                "instead (agent-safety)." % who)
            return "ask", ("EnterWorktree creates an isolated git worktree of this repository: the human decides "
                           "(agent-safety).")

        if low == "manage_subagents":
            action = str(inp.get("Action") or inp.get("action") or "").strip().lower()
            if action in ("kill", "kill_all") and (is_child or ro or hk):
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot stop or kill subagents (%s): only the Director manages subagents "
                                "(agent-safety)." % (who, action))
            return None

        if low == "swarm":
            action = str(inp.get("action") or inp.get("Action") or "").strip().lower()
            if action in ("status", "models"):
                return None
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot spawn or manage swarm agents (%s): report back to the Director instead "
                                "(agent-safety)." % (who, action or "swarm"))
            if action == "add":
                decisions = []
                ws_mode = str(inp.get("workspace") or inp.get("Workspace") or "").strip().lower()
                if ws_mode in ("branch", "share"):
                    decisions.append(("ask", "swarm(add) asks for an isolated workspace (workspace=%s), which creates "
                                             "a separate working copy/branch of the repository: the human decides "
                                             "(agent-safety)." % ws_mode))
                if self.spawn_agents == "never":
                    decisions.append(("deny", "Spawning extra agents is set to Not allowed in this project: agents "
                                              "cannot add swarm workers. Change \"Spawning extra agents\" on the "
                                              "Project rules page of the UE AgentKit app or run setup with "
                                              "--spawn-agents."))
                elif self.spawn_agents == "ask":
                    decisions.append(("ask", "Spawning extra agents is set to At user's request: add swarm worker "
                                             "`%s`? The human decides." % (inp.get("name") or "worker")))
                best = self._strongest(decisions)
                return best if best[0] else None
            return None

        if low in ("schedule", "create_trigger", "update_trigger", "delete_trigger", "run_workflow",
                   "croncreate", "remotetrigger", "schedulewakeup"):
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot schedule, change, or delete tasks or run workflows (%s): report back to "
                                "the Director instead (agent-safety)." % (who, call.tool))
            if self.spawn_agents == "never":
                return "deny", ("Spawning extra agents is set to Not allowed in this project: agents cannot call %s. "
                                "Change \"Spawning extra agents\" on the Project rules page of the UE AgentKit app "
                                "or run setup with --spawn-agents." % call.tool)
            if self.spawn_agents == "ask":
                return "ask", ("Spawning extra agents is set to At user's request: allow %s? The human decides."
                               % call.tool)
            return None

        if low in ("save_skill", "update_skill", "delete_skill"):
            if ro or hk:
                who = ro or hk
                return "deny", ("%s cannot create, change, or delete skills (%s): report back to the Director "
                                "instead (agent-safety)." % (who, call.tool))
            sname = str(inp.get("name") or inp.get("Name") or "").strip()
            if not sname and isinstance(inp.get("content"), str):
                m_sn = re.search(r"(?m)^\s*name\s*:\s*['\"]?([A-Za-z0-9_.:-]+)", inp["content"][:800])
                if m_sn:
                    sname = m_sn.group(1).strip()
            if not sname and isinstance(inp.get("skill_dir"), str) and inp["skill_dir"].strip():
                sname = os.path.basename(inp["skill_dir"].rstrip("/\\"))
            if self.on("kit-files") and sname and (sname.lower().startswith(SPECIALIST_PREFIX) or
                                                   sname.lower() == "report"):
                return "deny", ("%s cannot change or delete AgentKit's generated skill `%s` (agent-safety). "
                                "Custom skills live under your own name, not `uak-*` or `report`."
                                % (call.tool, sname))
            return "ask", ("%s writes or deletes a persistent Antigravity skill%s (outside the project in your "
                           "agent config): the human decides (agent-safety)."
                           % (call.tool, (" (`%s`)" % sname) if sname else ""))

        if low == "define_subagent":
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot define new subagents: only the Director can. Report back to the Director "
                                "instead (agent-safety)." % who)
            name = str(inp.get("name") or inp.get("Name") or "").strip()
            if name.lower().startswith(SPECIALIST_PREFIX):
                return "deny", ("define_subagent cannot create `%s`: the `uak-*` prefix is reserved for installed "
                                "AgentKit specialists so custom agents cannot impersonate them (agent-safety)." % name)
            if self.spawn_agents == "never":
                return "deny", ("Spawning extra agents is set to Not allowed in this project: agents cannot call "
                                "define_subagent (`%s`). Use an installed uak-* specialist or change \"Spawning "
                                "extra agents\" on the Project rules page of the UE AgentKit app." % (name or "custom"))
            if self.spawn_agents == "ask":
                caps = []
                if inp.get("enable_write_tools") is True:
                    caps.append("write tools")
                if inp.get("enable_mcp_tools") is True:
                    caps.append("MCP tools")
                if inp.get("enable_subagent_tools") is True:
                    caps.append("subagent tools")
                cap_text = ", ".join(caps) if caps else "read-only"
                return "ask", ("Spawning extra agents is set to At user's request: define custom subagent `%s` (%s)? "
                               "The human decides." % (name or "custom", cap_text))
            return None

        if low in ("invoke_subagent", "start_subagent"):
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot spawn other subagents (%s): only the Director delegates work. Report back "
                                "to the Director instead (agent-safety)." % (who, call.tool))
            subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) and inp.get("Subagents") else [inp]
            decisions = []
            for sub in subs:
                if not isinstance(sub, dict):
                    continue
                tname = str(sub.get("TypeName") or sub.get("type_name") or sub.get("subagent_type") or
                            sub.get("name") or "").strip()
                role_lbl = str(sub.get("Role") or sub.get("role") or "").strip()
                ws_mode = str(sub.get("Workspace") or sub.get("workspace") or "").strip().lower()
                if ws_mode in ("branch", "share"):
                    decisions.append(("ask", "%s asks for an isolated workspace (Workspace=%s for %s), which creates "
                                             "a separate working copy/branch of the repository: the human decides "
                                             "(agent-safety)." % (call.tool, ws_mode, role_lbl or tname or "subagent")))
                if not self.is_installed_specialist(tname):
                    shown = ("%s (%s)" % (tname or "subagent", role_lbl)) if role_lbl else (tname or "subagent")
                    if self.spawn_agents == "never":
                        decisions.append(("deny", "Spawning extra agents is set to Not allowed in this project: "
                                                  "cannot invoke non-roster subagent %s. Use an installed uak-* "
                                                  "specialist or change \"Spawning extra agents\" on the Project "
                                                  "rules page of the UE AgentKit app." % shown))
                    elif self.spawn_agents == "ask":
                        decisions.append(("ask", "Spawning extra agents is set to At user's request: invoke "
                                                 "non-roster subagent %s? The human decides." % shown))
            best = self._strongest(decisions)
            return best if best[0] else None

        if low in ("agent", "task",
                   "spawn_agent", "collaborationspawn_agent", "collaboration_spawn_agent",
                   "resume_agent", "collaborationresume_agent", "collaboration_resume_agent"):
            if is_child or ro or hk:
                who = ro or hk or call.who or "this subagent"
                return "deny", ("%s cannot spawn other agents (%s): only the Director delegates work. Report back to "
                                "the Director instead (agent-safety)." % (who, call.tool))
            is_codex_resume = low in ("resume_agent", "collaborationresume_agent", "collaboration_resume_agent")
            tname = "" if is_codex_resume else str(inp.get("agent_type") or inp.get("subagent_type") or "").strip()
            if is_codex_resume:
                resume_id = _norm_actor_id(inp.get("id") or inp.get("agent_id") or inp.get("target") or
                                           inp.get("resume") or "")
            else:
                resume_id = _norm_actor_id(inp.get("resume") or inp.get("agent_id") or "")
            if resume_id:
                rec = _find_child(_read_subagents(self.p), resume_id)
                if rec:
                    tname = str(rec.get("who") or "").strip()
            iso = str(inp.get("isolation") or "").strip().lower()
            decisions = []
            if iso == "worktree":
                decisions.append(("ask", "%s asks for an isolated git worktree (isolation=worktree for %s): the human "
                                         "decides (agent-safety)." % (call.tool, tname or "subagent")))
            if not self.is_installed_specialist(tname):
                shown = tname or str(inp.get("nickname") or inp.get("description") or "").strip()[:50] or "general helper"
                if self.spawn_agents == "never":
                    decisions.append(("deny", "Spawning extra agents is set to Not allowed in this project: cannot "
                                              "start non-roster agent %s. Use an installed uak-* specialist or change "
                                              "\"Spawning extra agents\" on the Project rules page of the UE AgentKit "
                                              "app." % shown))
                elif self.spawn_agents == "ask":
                    decisions.append(("ask", "Spawning extra agents is set to At user's request: start non-roster "
                                             "agent %s? The human decides." % shown))
            best = self._strongest(decisions)
            return best if best[0] else None

        return None

    def _decide_stock(self, call):
        self._own_dirs = self.own_data_dirs(call)
        orch = self._decide_orchestration(call)
        if orch:
            return orch
        role = self.readonly_role(call) if self.on("role-limits") else None
        if role:
            return self._decide_readonly(call, role)
        if call.role and call.role[len(SPECIALIST_PREFIX):] == HOUSEKEEPER_ROLE_ID and self.on("role-limits"):
            return self._decide_housekeeper(call, call.role)
        if self.is_editor_call(call):
            return self._strict_editor(call) or ("allow", "")
        if call.mcp_server and self._strict_gates(call) and self.maybe_editor_call(call):
            # strict delegation: an MCP server no project file names, whose call is shaped like the editor's or
            # that Claude Code's own config points at the editor, does not pass as harmless
            gate = self._strict_editor(call)
            if gate:
                return self._strongest([gate, self._decide_other(call)])
        return self._decide_other(call)

    def in_housekeeping(self, full):
        """7.96: True when `full` (an absolute path) is in the Housekeeper's area: the project notes
        (AgentKit/custom/notes.md, AgentKit/custom/notes/*.md), the scratch folder (AgentKit/.local/scratch/), setup's
        copies next to the owner's files (*.agentkit-new), Claude Code's subagent memory (.claude/agent-memory/ in
        the workspace) and the agent's own data folders (its auto memory, plans and temp folder: own_data_dirs)."""
        if self._under(full, self.project_dir):
            rel = self.rel(full).lower()
            if rel == "agentkit/custom/notes.md" or (rel.startswith("agentkit/custom/notes/") and rel.endswith(".md")):
                return True
            if rel == "agentkit/.local/scratch" or rel.startswith("agentkit/.local/scratch/"):
                return True
        if full.lower().endswith(".agentkit-new") and (self._under(full, self.project_dir) or
                                                       self._under(full, self.workspace)):
            return True
        ws_rel = self.rel_ws(full)
        if ws_rel is not None and (ws_rel.lower() + "/").startswith(".claude/agent-memory/"):
            return True
        return self.in_own_dirs(full)

    @staticmethod
    def _has_trunc_redirect(command, powershell=False):
        """True when `command` has a truncating `>` or `>|` output redirection (not `>>` append and not `>&2` dup)
        outside quotes."""
        ps = bool(powershell)
        esc = "\\`" if ps else "\\"
        text = str(command or "")
        quote, i, n = "", 0, len(text)
        while i < n:
            c = text[i]
            if quote:
                if quote == '"' and c in esc and i + 1 < n:
                    i += 2
                    continue
                if c == quote:
                    quote = ""
                i += 1
                continue
            if c in ("'", '"'):
                quote = c
                i += 1
                continue
            if not ps and c == "\\" and i + 1 < n:
                i += 2
                continue
            if c == ">":
                if text.startswith(">>", i):
                    i += 2
                    continue
                m = re.match(r">(?:\|)?(&(?:\d+|-))?", text[i:])
                if m and not m.group(1):
                    return True
                i += m.end() if m else 1
                continue
            i += 1
        return False

    def _decide_housekeeper(self, call, role):
        """7.96 / 10.55: the Housekeeper tidies notes, memory and scratch files and nothing else: its file tools write
        only in its area (in_housekeeping); its shell runs read-only commands, deletes files of its area by name and
        snapshots them with `uak backup`; the kit's own records (touched log, overlay history, hand-off items) are
        the Director's to clear; it never uses the editor or any other MCP server. Everything else is denied, whatever
        its agent file or AgentKit/custom/ says."""
        tail = (" The Housekeeper only tidies the project notes, the agents' memory, the scratch folder and setup's "
                ".agentkit-new copies; other work goes back to the Director.")
        if call.mcp_server or self.is_editor_call(call):
            return "deny", "%s does not use the editor or other MCP servers.%s" % (role, tail)
        if call.kind == "edit":
            outside = [self.rel(self._abs(x, call.cwd)) for x in call.paths
                       if not self.in_housekeeping(self._abs(x, call.cwd))]
            if outside or (not call.paths and call.path_unknown):
                return "deny", "%s may not write %s.%s" % (role, ", ".join(outside[:5]) or "a file it cannot name",
                                                          tail)
            return self._decide_other(call)
        if call.kind != "shell":
            return self._decide_other(call)
        if call.agent == "codex" and call.tool.lower() == "code_mode_exec":
            return "deny", ("%s cannot run code_mode_exec (arbitrary code execution cannot be verified).%s"
                            % (role, tail))
        if call.agent == "codex" and not (call.command or "").strip():
            return "deny", ("%s: this %s call has no readable command text, so the hook cannot check it.%s"
                            % (role, call.tool, tail))
        powershell = _is_powershell_call(call)
        cwd = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir
        hk_texts = [call.command] + nested_commands(call.command, powershell=powershell)
        hk_cmds = [words for t in hk_texts for words in line_commands(t, powershell)]
        hk_guarded = set()
        for words in hk_cmds:
            hk_guarded.update(uak_guarded_commands(words))
        if (hk_guarded & {"clear-log", "clear-history", "handoff-clear"}) or \
                (not hk_cmds and (_CLEAR_LOG_RX.search(call.command) or _CLEAR_HISTORY_RX.search(call.command) or
                                  _HOUSEKEEPER_UAK_RX.search(call.command))):
            return "deny", ("%s: the kit's own records (the touched-files log, the overlay window's history, the "
                            "hand-off note's open items) are not the Housekeeper's: the Director runs that command "
                            "itself when the human chose it.%s" % (role, tail))
        targets = _ps_slashes(call, shell_write_targets(call.command, cwd, powershell=powershell))
        outside = [t for _v, t in targets if not self.in_housekeeping(self._abs(t, cwd))]
        if outside:
            return "deny", "%s: this command writes or deletes %s.%s" % (role, ", ".join(outside[:5]), tail)
        # Enforce owner never_touch / ask_first and protect all project notes (including nested notes/**) from shell
        # deletion or truncating overwrite (`>` / `>|` / truncate / Set-Content); plain `>>` append stays allowed.
        has_trunc = self._has_trunc_redirect(call.command, powershell)
        owner_verdicts = []
        for v, t in targets:
            full_t = self._abs(t, cwd)
            rel_t = self.rel(full_t).lower()
            if (rel_t == "agentkit/custom/notes.md" or rel_t.startswith("agentkit/custom/notes/")) and \
                    (v != "redirect" or has_trunc):
                return "deny", ("%s: it never deletes or overwrites a project notes file from the shell (%s): edit "
                                "notes with its file tools, and a file that would be empty keeps one line saying "
                                "what it is for.%s" % (role, self.rel(full_t), tail))
            going = v in DELETE_VERBS or v.startswith("mv-from")
            try:
                mine = self.owner_says(t, cwd, going=going)
            except (ValueError, OSError):
                mine = None
            if mine:
                owner_verdicts.append(mine)
        owner_best = self._strongest(owner_verdicts)
        if owner_best[0] == "deny":
            return owner_best
        named = "Delete the files the human chose, one by one by name.%s" % tail
        if bulk_delete(call.command, powershell=powershell):
            return "deny", "%s: this command deletes files it does not name (a search or a pipe). %s" % (role, named)
        scan_txt = _vcs_scan_text(call.command, powershell)
        if any(name == "recursive delete" and rx.search(scan_txt) for name, rx in VCS_ASK_RULES) or \
                any(vcs_ask_words(w, cwd=cwd) == "recursive delete" for w in hk_cmds):
            return "deny", "%s: this command deletes a whole folder. %s" % (role, named)
        deletes = 0
        cur_cwd = cwd
        for _sep, seg in shell_segments(call.command, powershell):
            raw_words, _redirs, _quoted = _shell_words(seg, powershell)
            words = _command_words(raw_words)
            if not words:
                continue
            verb = _plain_verb(words[0]).lower()
            if verb in ("cd", "chdir", "pushd", "set-location", "sl", "push-location"):
                ops = [t for t in words[1:] if not t.startswith("-")]
                if ops and not re.search(r"[$`%]", ops[0]):
                    cand = ops[0] if os.path.isabs(ops[0]) else os.path.join(cur_cwd, ops[0])
                    cur_cwd = os.path.normpath(cand)
                continue
            if verb in DELETE_VERBS or verb in ("remove-item", "ri"):
                if [w for w in words[1:] if not w.startswith("-") and re.search(r"[*?\[$`{]", w)]:
                    return "deny", ("%s: this command deletes files by a wildcard or a variable, so the files are "
                                    "not named. %s" % (role, named))
                notes = [w for w in words[1:] if not w.startswith("-") and (
                         self.rel(self._abs(w, cur_cwd)).lower() == "agentkit/custom/notes.md" or
                         self.rel(self._abs(w, cur_cwd)).lower().startswith("agentkit/custom/notes/"))]
                if notes:
                    return "deny", ("%s: it never deletes a whole notes file (%s): it shortens it, and a file that "
                                    "would be empty keeps one line saying what it is for.%s" % (role, notes[0], tail))
                deletes += 1
                continue                            # its targets were checked above
            args = words[1:]
            if verb in _INTERPRETERS:               # sh AgentKit/tools/uak backup ..., python3 uak.py backup ...
                script = next((j for j, x in enumerate(args) if not x.startswith("-") and x.lower() != "utf8"), None)
                if script is not None and _plain_verb(args[script]) in _UAK_NAMES:
                    verb, args = "uak", args[script + 1:]
            if verb in _UAK_NAMES and args and args[0].lower() == "backup":
                # a snapshot of the notes or memory it is about to change: only files of its area, and never
                # --restore, --task or --keep (putting files back and pruning snapshots are the human's)
                files = [x for x in args[1:] if not x.startswith("-")]
                flags = [x for x in args[1:] if x.startswith("-")]
                if files and not [f for f in flags if f not in ("--json", "--dry-run")] and \
                        all(self.in_housekeeping(self._abs(f, cur_cwd)) for f in files):
                    continue
            v = readonly_shell_verdict(seg, powershell=powershell, cwd=cur_cwd)
            if v[0]:
                return "deny", ("%s: %s. It runs read-only commands, deletes files of its area by name, and edits "
                                "notes and memory with its file tools.%s" % (role, v[1], tail))
        if owner_best[0]:
            return owner_best
        if deletes and targets:
            # every target is in its area and every other part of the line only reads: a scratch file or an
            # .agentkit-new copy the human chose (the uak-cleanup skill) is deleted without a second question
            # (_decide_other asks before any delete under Config/ or Source/, .agentkit-new copies included)
            return "allow", ""
        return self._decide_other(call)

    def _patch_unreadable(self, call, what):
        """10.1, the owner: "is there a way to audit it before asking if its a patch whose target files the hook
        cannot read?" A patch whose files cannot be read is first sent BACK TO THE AGENT (a deny that says how to
        send it so it can be checked): the agent sends it again and the human is not bothered. Only when the same
        session keeps sending patches that cannot be read (PATCH_BOUNCES times in PATCH_BOUNCE_WINDOW) is the human
        asked. Never raises."""
        how = ("Send it again in a form the hook can check: each file on its own line (`*** Update File: "
               "Source/A.cpp`, `*** Add File:`, `*** Delete File:`), or a diff with its file lines (`--- "
               "a/Source/A.cpp` and `+++ b/Source/A.cpp`), or a patch file the command names (`git apply "
               "fix.patch`). A patch piped in from another program cannot be checked.")
        count = 0
        try:
            path = os.path.join(self.p.local_dir, PATCH_BOUNCE_FILE)
            doc = load_json_or(path, None)
            doc = doc if isinstance(doc, dict) else {}
            now = time.time()
            key = str(call.session or "-")[:120]
            times = [t for t in (doc.get(key) or []) if isinstance(t, (int, float)) and now - t < PATCH_BOUNCE_WINDOW]
            count = len(times)
            times.append(round(now, 1))
            doc = dict((k, v) for k, v in list(doc.items())[-40:] if isinstance(v, list))
            doc[key] = times[-10:]
            ensure_dir(self.p.local_dir)
            write_json_atomic(path, doc)
        except Exception:  # noqa: BLE001 - the count is never worth a failed hook: then the human is asked
            count = PATCH_BOUNCES
        if count >= PATCH_BOUNCES:
            return "ask", ("AgentKit's hook still cannot read which files the patch of %s changes (it was sent back "
                           "%d times), so it cannot check them against the project's rules: the human decides."
                           % (what, count))
        return "deny", ("AgentKit's hook cannot read which files the patch of %s changes, so it was not run and "
                        "nothing was changed. %s" % (what, how))

    @staticmethod
    def _clears_readonly_bit(words):
        if not words:
            return False
        verb = _plain_verb(words[0])
        if verb == "attrib":
            return any(w.lower() == "-r" for w in words[1:])
        if verb == "chmod":
            return any(re.match(r"^(?:[ugoa]*\+w|[0-7]*[2367][0-7]{0,2})$", w) for w in words[1:])
        if verb == "set-itemproperty":
            return any("isreadonly" in w.lower() for w in words[1:])
        return False

    def _decide_other(self, call):
        """decide() for the main agent and the specialists, for every call that is not the editor's."""
        unread_on = self.on("unreadable-changes")
        if unread_on and call.kind == "edit" and call.path_unknown and re.search(r"patch", call.tool, re.I):
            return self._patch_unreadable(call, "this %s call" % call.tool)        # 10.1: for every agent
        if unread_on and call.kind == "edit" and call.path_unknown and (call.format == "antigravity" or
                                                                        call.spec.get("ask_unknown_path")):
            return "ask", ("AgentKit's hook cannot see which file this %s call changes (it found no file path in "
                           "the tool's arguments), so it cannot check it against the project's rules: the human "
                           "decides." % call.tool)
        patched = getattr(call, "shell_patch_paths", None)
        if call.kind == "shell" and patched is not None and not patched and unread_on:
            return self._patch_unreadable(call, "this command")
        patch_verdict = (None, "")
        if call.kind == "shell" and patched:
            verbs = getattr(call, "shell_patch_verbs", {})
            p_best = self._strongest([self.classify_path(x, call.cwd, verb=verbs.get(x)) for x in patched])
            if p_best[0] == "deny":
                return p_best
            strict = self._strict(call, patched)
            if strict:
                return strict
            if p_best[0]:
                patch_verdict = p_best      # keep "ask" so a chained "deny" write in the same shell line still wins
        if call.kind == "edit":
            best = self._strongest([(self.on("mcp-servers") and self.uproject_mcp_edit(call)) or (None, "")] +
                                   [self.classify_path(x, call.cwd, verb=getattr(call, "path_verbs", {}).get(
                                       x, getattr(call, "path_verb", None))) for x in call.paths])
            if best[0] == "deny":
                return best
            strict = self._strict(call, call.paths)
            if strict:
                return strict
            if best[0]:
                return best
            return "allow", ""
        if call.kind == "shell":
            if call.agent == "codex" and not (call.command or "").strip() and unread_on:
                return "ask", ("AgentKit's hook cannot read the command inside this %s call (no command/cmd/code "
                               "text found), so it cannot check it against the project's rules: the human decides."
                               % call.tool)
            powershell = _is_powershell_call(call)
            cwd = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir
            where = []
            targets = _ps_slashes(call, shell_write_targets(call.command, cwd, where=where, powershell=powershell))
            best = self._strongest([patch_verdict] +
                                   [self.classify_path(t, call.cwd, verb=v, shell=True) for v, t in targets] +
                                   self.target_decisions(call, targets, where))
            if best[0] == "deny":
                return best
            # 7.1: also the files a loop, a variable or a wildcard names (for f in Source/*.cs; do sed -i .. "$f")
            strict = self._strict(call, [t for _v, t in targets] + getattr(self, "_named", [])[:400]) or \
                self._strict_editor_shell(call)
            if strict:
                return strict
            # the line itself, and the command text that Start-Process, pwsh -Command, cmd /c or bash -c in it run
            texts = [call.command] + nested_commands(call.command, powershell=powershell)
            # a line continued in the middle of a word (git pu\<new line>sh): the shell glues the two halves
            glued = re.sub(r"(?<=\S)[\\`^]\r?\n(?=\S)", "", call.command)
            if glued != call.command:
                texts += [glued] + nested_commands(glued, powershell=powershell)
            commands = [words for t in texts for words in line_commands(t, powershell)]
            vcs_texts = [_vcs_scan_text(t, powershell) for t in texts]
            vcs = [name for name, rx in VCS_ASK_RULES if any(rx.search(vt) for vt in vcs_texts)] + \
                [name for name in (vcs_ask_words(words, cwd=cwd) for words in commands) if name]
            if not vcs:
                # the same verbs behind any first words, in quoted text that is run later, in a here-document
                vcs = [name for name in (vcs_ask_anywhere(words, cwd=cwd) for vt in vcs_texts
                                         for words in command_word_lists(vt, powershell=powershell))
                       if name][:1]
            if vcs and self.on("version-control"):
                return "ask", ("This command does %s, which always needs the human's yes first (agent-safety). "
                               "State what it changes, why, and how to undo it." % vcs[0])
            setup_run = next((n for n in (setup_run_words(words) for words in commands) if n), "")
            if setup_run and setup_run != SETUP_RERUN and self.on("kit-files"):
                return "ask", ("This command runs AgentKit setup with %s. Setup rewrites the hook lines, the roles' "
                               "tool limits and the project's settings, so a run that changes a setting or takes "
                               "AgentKit out needs the human's yes first (agent-safety). A plain re-run that keeps "
                               "the saved answers (`AgentKit/agentkit --yes`) is not asked about." % setup_run)
            changes_mcp = next((n for n in (mcp_config_words(words) for words in commands) if n), "")
            if changes_mcp and self.on("mcp-servers"):
                return "ask", ("This command does %s: it changes which MCP servers the agents can call, the editor "
                               "link among them, so it needs the human's yes first (agent-safety). Afterwards "
                               "`uak doctor` shows what the agents really use." % changes_mcp)
            bulk = bulk_delete(call.command, powershell=powershell)
            if bulk and self.on("bulk-delete"):
                return "ask", ("This command deletes files it does not name (%s): a bulk delete always needs the "
                               "human's yes first (agent-safety). List the files first, then state what it deletes, "
                               "why, and how to undo it." % bulk)
            if unread_on and encoded_powershell(call.command, powershell=powershell):
                return "ask", ("This command runs an encoded PowerShell command (-EncodedCommand), which the hook "
                               "cannot read: write the command out instead, or get the human's yes (agent-safety).")
            guarded_tags = set()
            for words in commands:
                guarded_tags.update(uak_guarded_commands(words))
            unq_texts = [_unquoted(_join_continued(t), powershell) for t in texts]
            if self.on("snapshots") and ("restore-task" in guarded_tags or
                                         (not commands and any(_undoes_task(u) for u in unq_texts))):
                return "ask", ("This command puts back every file snapshotted during the current task, throwing away "
                               "the task's work on them: that is the human's call (agent-safety). Show them "
                               "`uak backup --restore --task --dry-run` first.")
            for target in restore_targets(call.command, powershell=powershell):
                # 6.9: a restore writes over its file, so it gets that file's answer (an asset stays restorable:
                # putting back its snapshot is what `uak backup` is for)
                # 7.1: under strict delegation the Director does not put files back either (it is a change)
                held = self._strict(call, [target])
                if held:
                    return held
                try:
                    mine = self.owner_says(target, call.cwd)        # 10.3: also for an asset (10.2 skipped it)
                except (ValueError, OSError):
                    mine = None
                if mine:
                    return mine[0], "`uak backup --restore` would put an older copy over it. " + mine[1]
                if os.path.splitext(target)[1].lower() in BINARY_ASSET_EXTS:
                    continue
                verdict, why = self.classify_path(target, call.cwd)
                if verdict in ("deny", "ask"):
                    return verdict, "`uak backup --restore` would put an older copy over it. " + why
            if self.on("snapshots") and ("backup-keep" in guarded_tags or
                                         (not commands and any(_BACKUP_KEEP_RX.search(u) for u in unq_texts))):
                return "ask", ("This command sets how many snapshots `uak backup` keeps (--keep): with a small number "
                               "it deletes the older snapshots, the way back when a change goes wrong, so it needs "
                               "the human's yes (agent-safety).")
            if self.on("kit-files") and ("clear-log" in guarded_tags or
                                         (not commands and any(_CLEAR_LOG_RX.search(u) for u in unq_texts))):
                return "ask", ("This command deletes the touched-files log, the hooks' record of what every agent "
                               "changed: that is the human's call (`uak touched --new-task` starts a new task and "
                               "keeps the log).")
            if self.on("kit-files") and ("clear-history" in guarded_tags or
                                         (not commands and any(_CLEAR_HISTORY_RX.search(u) for u in unq_texts))):
                return "ask", ("This command deletes the history of earlier tasks that the overlay window keeps for "
                               "the human: that is the human's call.")
            if self.vcs_kind == "perforce" and self.on("version-control") and (
                    any(READONLY_BIT_RULE[1].search(u) for u in unq_texts) or
                    any(self._clears_readonly_bit(w) for w in commands)):
                return "ask", ("This command does %s, which always needs the human's yes first (agent-safety)."
                               % READONLY_BIT_RULE[0])
            popup_destr = next((w for w in (editor_popup_destructive_words(words) for words in commands) if w), "")
            if popup_destr and self.autonomy != "autonomous":
                return "ask", ("This command takes a destructive Unreal popup choice (%s): at autonomy level %s this "
                               "needs the human's yes first (agent-safety)." % (popup_destr, self.autonomy))
            if best[0]:
                return best
            return "allow", ""
        return "allow", ""


def _enabled_agents(project):
    agents = cfg_get(project.config, "agents") or []
    return [agents] if isinstance(agents, str) else list(agents)


def _hooks_doc(path):
    """A host settings file as a dict, or None: missing, not readable, or not a JSON object (comments and trailing
    commas are read, as Gemini CLI itself reads them)."""
    try:
        doc = loads_json_lenient(read_text(path))
    except (OSError, IOError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def claude_settings_doc(path):
    """A Claude Code settings file as Claude Code itself reads it: a dict, or None. Claude Code skips the WHOLE
    file when it is not strict JSON: a // or /* */ comment, a trailing comma, a file that is cut off. Then no hook,
    no deny list and no switch in it counts (tried with Claude Code 2.1.325, which logs "Invalid or malformed
    JSON"; a byte order mark at the start is fine). Setup has the same reader (generate.claude_reads)."""
    try:
        doc = json.loads(read_text(path))
    except (OSError, IOError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def claude_user_settings():
    """The user's own Claude Code settings file on this computer (settings.json in claude_config_dir()): it counts
    for every project, below the project's two files."""
    return os.path.join(claude_config_dir(), "settings.json")


def hooks_switched_off(agent, docs):
    """"" or how AgentKit's hook lines of `agent` are switched off in its settings files (`docs`: the parsed files,
    for Gemini CLI and Antigravity in _hook_settings_files order). Each of the three agents has a documented
    switch that leaves the lines in the file and stops them from running:
    - Antigravity: "enabled": false inside the hook's own group (antigravity.google/docs/hooks);
    - Claude Code: "disableAllHooks": true (code.claude.com/docs/en/hooks). `docs` in the order the last one wins:
      the user's own file (claude_user_settings), settings.json, settings.local.json, each as Claude Code reads it
      (claude_settings_doc);
    - Gemini CLI: "hooksConfig": {"enabled": false}, or AgentKit's hook names in its "disabled" list (Gemini CLI's
      settings schema; "hooks": {"disabled": [...]} in older versions).
    Not seen here: a switch in Gemini CLI's own user settings, the Hooks switch in the Antigravity App's settings,
    and Claude Code settings an organisation sets from outside (managed settings, --settings)."""
    docs = [d for d in docs if isinstance(d, dict)]
    if agent == "antigravity":
        for d in docs:
            group = d.get(ANTIGRAVITY_HOOK_NAME)
            if isinstance(group, dict) and group.get("enabled") is False:
                return '"enabled": false under "%s"' % ANTIGRAVITY_HOOK_NAME
    elif agent in ("claude", "qwen"):         # 9.9: Qwen Code has the same switch (its hooks.md)
        values = [d.get("disableAllHooks") for d in docs if isinstance(d.get("disableAllHooks"), bool)]
        if values and values[-1]:            # the last file that has the key wins (settings.local.json is last)
            return '"disableAllHooks": true'
    elif agent == "gemini":
        for d in docs:
            config = d.get("hooksConfig") if isinstance(d.get("hooksConfig"), dict) else {}
            if config.get("enabled") is False:
                return '"hooksConfig": {"enabled": false}'
            old = d.get("hooks") if isinstance(d.get("hooks"), dict) else {}
            for where, names in (("hooksConfig", config.get("disabled")), ("hooks", old.get("disabled"))):
                if isinstance(names, list) and any(isinstance(n, str) and n.startswith("uak-agentkit")
                                                   for n in names):
                    return 'AgentKit\'s hook names in the "disabled" list under "%s"' % where
    return ""


def goose_plugin_off(project):
    """9.9: "" or how goose is told to skip AgentKit's plugin: its name in "disabledPlugins" of goose's settings,
    the project's (.config/goose/settings.json) or the user's own (goose's hooks page, "Disable a plugin")."""
    ws = os.path.normpath(os.path.join(project.dir, str(cfg_get(project.config, "workspace") or ".")))
    for path in (os.path.join(ws, ".config", "goose", "settings.json"),
                 os.path.join(os.path.expanduser("~"), ".config", "goose", "settings.json")):
        doc = load_json_or(path, None)
        names = doc.get("disabledPlugins") if isinstance(doc, dict) else None
        if isinstance(names, list) and "ue-agentkit" in names:
            return '"disabledPlugins" names ue-agentkit in %s' % path
    return ""


def _strip_toml_comment(line):
    quote = ""
    esc = False
    for i, ch in enumerate(line):
        if quote:
            if quote == '"' and esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            return line[:i].strip()
    return line.strip()


def _parse_toml_bool(val):
    low = val.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return None


def _codex_flags_from_toml(text):
    try:
        import tomllib
        doc = tomllib.loads(text)
        managed = doc.get("allow_managed_hooks_only")
        managed = managed if isinstance(managed, bool) else None
        hooks_key, hooks_val = "hooks", None
        feat = doc.get("features")
        if isinstance(feat, dict):
            if isinstance(feat.get("hooks"), bool):
                hooks_key, hooks_val = "hooks", feat["hooks"]
            elif isinstance(feat.get("codex_hooks"), bool):
                hooks_key, hooks_val = "codex_hooks", feat["codex_hooks"]
        return managed, hooks_key, hooks_val
    except (ImportError, ValueError):
        pass
    section = ""
    file_hooks, hooks_key, hooks_src_key = None, "hooks", None
    file_managed = None
    multi = ""
    for raw in text.splitlines():
        if multi:
            if multi in raw:
                idx = raw.find(multi) + 3
                rest = raw[idx:]
                multi = ""
                if not rest.strip():
                    continue
                raw = rest
            else:
                continue
        line = _strip_toml_comment(raw)
        if not line:
            continue
        for delim in ('"""', "'''"):
            if line.count(delim) % 2 == 1:
                multi = delim
                break
        if multi:
            continue
        if line.startswith("["):
            if re.match(r'^\[\s*(?:features|"features"|\'features\')\s*\]$', line, re.I):
                section = "features"
            else:
                section = "_other"
            continue
        if "=" not in line:
            continue
        k, _sep, v = line.partition("=")
        key = k.strip().strip("\"'").lower()
        val = v.strip()
        if section == "" and key == "allow_managed_hooks_only":
            b = _parse_toml_bool(val)
            if b is not None:
                file_managed = b
        elif section == "features" and key in ("hooks", "codex_hooks"):
            b = _parse_toml_bool(val)
            if b is not None:
                if key == "hooks" or hooks_src_key != "hooks":
                    file_hooks, hooks_key, hooks_src_key = b, key, key
        elif section == "" and re.fullmatch(r'(?:features|"features"|\'features\')\s*\.\s*(?:hooks|"hooks"|\'hooks\'|codex_hooks|"codex_hooks"|\'codex_hooks\')', k.strip(), re.I):
            sub_k = k.strip().split(".", 1)[1].strip().strip("\"'").lower()
            b = _parse_toml_bool(val)
            if b is not None:
                if sub_k == "hooks" or hooks_src_key != "hooks":
                    file_hooks, hooks_key, hooks_src_key = b, sub_k, sub_k
        elif section == "" and key == "features" and val.startswith("{") and val.endswith("}"):
            blanked = re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', '""', val[1:-1])
            m_h = re.search(r"\bhooks\s*=\s*(true|false)\b", blanked, re.I)
            m_c = re.search(r"\bcodex_hooks\s*=\s*(true|false)\b", blanked, re.I)
            if m_h:
                file_hooks, hooks_key, hooks_src_key = (m_h.group(1).lower() == "true"), "hooks", "hooks"
            elif m_c and hooks_src_key != "hooks":
                file_hooks, hooks_key, hooks_src_key = (m_c.group(1).lower() == "true"), "codex_hooks", "codex_hooks"
    return file_managed, hooks_key, file_hooks


def codex_hooks_off(project):
    """10.50: '' or how Codex is configured to skip AgentKit's project hooks:
    - [features] hooks = false (or deprecated alias codex_hooks = false)
    - top-level allow_managed_hooks_only = true (skips project/user/plugin hooks; cannot be cleared by project config)
    Checks user ($CODEX_HOME/config.toml or ~/.codex/config.toml), workspace .codex/config.toml, and project
    .codex/config.toml (later files override earlier ones for [features] hooks)."""
    home = (os.environ.get("CODEX_HOME") or "").strip() or os.path.join(os.path.expanduser("~"), ".codex")
    ws = os.path.normpath(os.path.join(project.dir, str(cfg_get(project.config, "workspace") or ".")))
    paths = [os.path.join(home, "config.toml"), os.path.join(ws, ".codex", "config.toml")]
    proj_cfg = os.path.join(project.dir, ".codex", "config.toml")
    if os.path.normcase(proj_cfg) != os.path.normcase(paths[-1]):
        paths.append(proj_cfg)
    hooks_val, hooks_key, hooks_src = None, "hooks", ""
    managed_val, managed_src = None, ""
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            text = read_text(path)
        except (OSError, IOError):
            continue
        file_managed, f_key, file_hooks = _codex_flags_from_toml(text)
        if file_managed is True and managed_val is not True:
            managed_val, managed_src = True, path
        if file_hooks is not None:
            hooks_val, hooks_key, hooks_src = file_hooks, f_key, path
    if managed_val is True:
        return '"allow_managed_hooks_only = true" in %s' % managed_src
    if hooks_val is False:
        return '"[features] %s = false" in %s' % (hooks_key, hooks_src)
    return ""


def hooks_switch_at(agent, docs):
    """The place in `docs` of the file whose setting switches the hooks off (hooks_switched_off), or -1. For Claude
    Code and Qwen Code that is the last file that has the key: the file to name to the owner, which is not always
    the file that holds the hook lines."""
    if agent in ("claude", "qwen"):
        at = [i for i, d in enumerate(docs) if isinstance(d, dict) and isinstance(d.get("disableAllHooks"), bool)]
        return at[-1] if at and docs[at[-1]]["disableAllHooks"] else -1
    return next((i for i, d in enumerate(docs) if hooks_switched_off(agent, [d])), -1)


# the event that checks a call before it runs, as each agent's hook file names it: the wall
_PRE_TOOL_EVENTS = ("PreToolUse", "preToolUse", "BeforeTool")


def hook_host_states(project):
    """[(agent, state, file, why)] for every enabled agent this kit has hooks for, from what its settings file
    really holds: "on" (uak's hook lines are there), "off" (they are there, and a file switches them off:
    hooks_switched_off; `file` is then the file that holds the switch), "partial" (hook lines are there, but not the
    ones that check a call before it runs: every agent but Claude Code, which has a doctor line
    of its own for that), "missing" (no hook lines in the file), "unread" (Claude Code only: the lines are in the
    file, and Claude Code skips that file: claude_settings_doc). `file` is relative to the project folder; the
    user's own Claude Code settings file, which can hold the switch, is given with its full path."""
    agents = _enabled_agents(project)
    by_agent = {}
    for agent, path, keys in _hook_settings_files(project):
        if agent in agents:
            by_agent.setdefault(agent, []).append((path, keys))
    out = []
    for agent, files in by_agent.items():
        docs, holding, partial, unread, loose = [], [], [], [], []
        for path, keys in files:
            doc = _hooks_doc(path)
            loose.append(doc)
            # Claude Code skips a settings file that is not strict JSON: nothing in it counts
            counts = claude_settings_doc(path) if agent == "claude" else doc
            docs.append(counts)
            node = doc
            for k in keys:
                node = node.get(k) if isinstance(node, dict) else None
            text = json.dumps(node) if node is not None else ""
            if "uak" in text and "hook" in text:
                if counts is None:
                    unread.append(path)
                    continue
                holding.append(path)
                pre = json.dumps([node.get(k) for k in _PRE_TOOL_EVENTS]) if isinstance(node, dict) else ""
                if agent != "claude" and not ("uak" in pre and "pre-tool" in pre):
                    partial.append(path)
        rel = [os.path.relpath(path, project.dir) for path in holding]
        if not holding and unread:
            out.append((agent, "unread", os.path.relpath(unread[0], project.dir),
                        "has a comment or a trailing comma, and Claude Code does not read a settings file like "
                        "that: no hooks and no deny list come from it"))
            continue
        if not holding:
            # which file to name: the one that exists and cannot be read, else the one setup writes them to (Claude
            # Code with local files: settings.local.json, the second one)
            path = next((f for (f, _k), d in zip(files, loose) if d is None and os.path.isfile(f)),
                        files[-1 if agent == "claude" and project_vcs_files(project) == "local" else 0][0])
            why = "is not plain JSON" if os.path.isfile(path) and _hooks_doc(path) is None else \
                "holds no AgentKit hook lines" if os.path.isfile(path) else "does not exist"
            out.append((agent, "missing", os.path.relpath(path, project.dir), why))
            continue
        named = [os.path.relpath(path, project.dir) for path, _keys in files]
        if agent == "claude":
            # the user's own settings count too, below the project's two files
            user = claude_user_settings()
            docs = [claude_settings_doc(user)] + docs
            named = ["%s (your own Claude Code settings, which count for every project)" % user] + named
        elif agent == "qwen":
            qpath = os.path.join(os.path.expanduser("~"), ".qwen", "settings.json")
            if os.path.isfile(qpath):
                docs = [_hooks_doc(qpath)] + docs
                named = ["%s (your own Qwen Code settings, which count for every project)" % qpath] + named
        elif agent == "antigravity":
            gpath = os.path.join(os.path.expanduser("~"), ".gemini", "config", "hooks.json")
            if os.path.isfile(gpath):
                docs = [_hooks_doc(gpath)] + docs
                named = ["%s (your global Antigravity hooks file)" % gpath] + named
        off = hooks_switched_off(agent, docs)
        at = hooks_switch_at(agent, docs) if off else -1
        if agent == "goose" and not off:
            off = goose_plugin_off(project)
        if agent == "codex" and not off:
            off = codex_hooks_off(project)
        if off and at >= 0:
            out.append((agent, "off", named[at], off))
            continue
        for path, r in zip(holding, rel):
            if path in partial and not off:
                out.append((agent, "partial", r, "the lines that check a call before it runs are not in it"))
            else:
                out.append((agent, "off" if off else "on", r, off))
    return out


def installed_hook_hosts(project):
    """["claude (.claude/settings.json)", ...]: the enabled agents whose settings hold uak's hook entries and do
    not switch them off (hook_host_states)."""
    return ["%s (%s)" % (agent, rel) for agent, state, rel, _why in hook_host_states(project) if state == "on"]


def hook_coverage(project):
    """(hooks record this project's edits, the enabled agents whose edits they never see). Hooks record edits when
    they are on in project.json AND installed for at least one enabled agent (a Codex-only project has none). The
    second value names the enabled agents without hook lines in a project where another agent has them: what such
    an agent does is not in the touched-files log, and the commands that read the log say so."""
    found = installed_hook_hosts(project) if cfg_get(project.config, "hooks") is not False else []
    with_hooks = set(f.split(" ", 1)[0] for f in found)
    return bool(found), [a for a in _enabled_agents(project) if a not in with_hooks] if found else []


def hooks_wanted(project):
    """Whether hooks record this project's edits (hook_coverage). uak itself also writes the touched-files log, so
    its existence says nothing."""
    return hook_coverage(project)[0]


def no_hooks_why(project, short=False):
    """Why nothing records this project's edits, for the commands that read the touched-files log: hooks are
    switched off in project.json, or they are on there and none of the project's agents has them (Codex alone, a
    hook file setup could not change). Never "hooks are off" for the second case: no setup answer turns them on."""
    off = cfg_get(project.config, "hooks") is False
    if short:
        return "off" if off else "on in project.json, but no agent of this project has them"
    return "hooks are off in project.json" if off else "no agent of this project has hooks"


def no_hooks_note(without):
    """One sentence for the commands that read the touched-files log, or "": some enabled agents have no hooks."""
    if not without:
        return ""
    return ("Not in this log: what was done in %s (no hooks there). For that work, check version control or file "
            "times." % ", ".join(without))


def touched_log_path(project):
    return os.path.join(project.local_dir, TOUCHED_LOG_NAME)


def hooks_log(project, text):
    """Append one line to AgentKit/.local/hooks.log (best effort; rolled over to hooks.log.1 at 1 MB)."""
    try:
        ensure_dir(project.local_dir)
        path = os.path.join(project.local_dir, "hooks.log")
        if os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (iso_now(), text.replace("\n", " ")[:2000]))
    except (OSError, IOError):
        pass


def _last_log_line(path, session=None, actor=None):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - (32768 if actor is not None else (16384 if session else 4096))))
            tail = f.read().decode("utf-8", "replace").strip().splitlines()
        if not tail:
            return None
        if not session and actor is None:
            return json.loads(tail[-1])
        for raw in reversed(tail):
            try:
                doc = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(doc, dict):
                continue
            if session and doc.get("session") != session:
                continue
            if actor is not None and str(doc.get("id") or doc.get("who") or "") != actor:
                continue
            return doc
        return None
    except (OSError, IOError, ValueError):
        return None


def append_touched(project, entry):
    """Append a JSON line to the touched-files log, trimming it to TOUCHED_LOG_MAX_LINES now and then. Hosts that
    also read each other's hook files (Copilot and Cursor import Claude's) fire twice for one call: an entry equal
    to the previous one but for host and time, within two seconds, is not written again."""
    path = touched_log_path(project)
    ensure_dir(project.local_dir)
    previous = _last_log_line(path)
    event = entry.get("event")
    if isinstance(previous, dict) and event in ("post-tool", "subagent-start", "subagent-stop"):
        t0, t1 = _parse_iso(previous.get("t")), _parse_iso(entry.get("t"))
        close = t0 is not None and t1 is not None and abs(t1 - t0) <= 2
        same_call = all(previous.get(k) == entry.get(k) for k in ("event", "kind", "paths", "command"))
        if event != "post-tool":
            same_call = same_call and previous.get("who") == entry.get("who")
        # the same host twice (an identical post-tool line), or a second host (another --agent) that reads the
        # first host's hook file and so reports the same call with its own session id and attribution
        twice = event == "post-tool" and same_call and all(previous.get(k) == entry.get(k) for k in ("session", "who"))
        other_host = same_call and previous.get("agent") != entry.get("agent")
        if close and (twice or other_host):
            return
    elif isinstance(previous, dict) and event == "pre-tool" and previous.get("event") == "pre-tool":
        # the same denied or asked call answered twice: two settings files of one host hold the hook lines (with
        # local files in git, Claude Code started next to the .uproject reads the repository root's file and the
        # project folder's copy)
        t0, t1 = _parse_iso(previous.get("t")), _parse_iso(entry.get("t"))
        if t0 is not None and t1 is not None and abs(t1 - t0) <= 2 and all(
                previous.get(k) == entry.get(k) for k in ("decision", "agent", "who", "tool", "kind", "paths",
                                                          "command", "session")):
            return
    if "ts" not in entry:
        entry = dict(entry, ts=round(time.time(), 3))   # 7.0: the precise time, for the task undo
    line = json.dumps(entry, separators=(",", ":"), sort_keys=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    try:
        size = os.path.getsize(path)
        # looked at each time the file grows past another 256 KB (not on every line, which would read it each time)
        step = 256 * 1024
        if size > 512 * 1024 and size // step != (size - len(line.encode("utf-8")) - 1) // step:
            lines = read_text(path).splitlines()
            cut, dropped = _touched_cut(lines, str(load_session(project).get("task_started") or ""))
            if cut > 0:
                keep = lines[cut:]
                if dropped:
                    keep.insert(0, json.dumps({"event": "trimmed", "dropped": dropped, "t": entry.get("t") or iso_now(),
                                               "ts": round(time.time(), 3)}, separators=(",", ":"), sort_keys=True))
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("\n".join(keep) + "\n")
                os.replace(tmp, path)
    except (OSError, IOError, ValueError):
        pass


def _touched_cut(lines, since):
    """(cut, dropped): how many of the touched-files log's oldest lines go when it is trimmed, and how many of them
    belong to the task of now. 7.1: the task of now (the lines from `since`, its start time, on) keeps all of its
    lines: until 7.0 a long task lost its first lines without a word, so `uak touched` listed too few files and the
    task undo no longer saw that a file was changed before its first snapshot. Only a task with more than
    TOUCHED_TASK_MAX_LINES lines loses its oldest ones, and then a "trimmed" line says how many."""
    half = TOUCHED_LOG_MAX_LINES // 2
    cut = len(lines) - half
    if cut <= 0:
        return 0, 0
    first = None                        # the first line of the task of now among the lines that would go
    if since:
        for i in range(cut):
            m = _TOUCHED_T_RX.search(lines[i])
            if m and m.group(1) >= since and '"event":"trimmed"' not in lines[i]:
                first = i
                break
    if first is not None and len(lines) - first <= TOUCHED_TASK_MAX_LINES:
        cut = first
    elif first is not None:
        cut = len(lines) - TOUCHED_TASK_MAX_LINES // 2
    dropped = 0
    for i in range(cut):
        if '"event":"trimmed"' in lines[i]:
            m, t = re.search(r'"dropped":(\d+)', lines[i]), _TOUCHED_T_RX.search(lines[i])
            if since and t and t.group(1) >= since:
                dropped += int(m.group(1)) if m else 1      # what an earlier trim of this task dropped stays counted
        elif first is not None and i >= first:
            dropped += 1
    return cut, dropped


_TOUCHED_T_RX = _rx(r'"t":"([^"]*)"')


def touched_dropped(entries):
    """How many lines of these touched-files entries a trim dropped (0 = the list is whole)."""
    total = 0
    for e in entries:
        if e.get("event") == "trimmed":
            try:
                total += int(e.get("dropped") or 0)
            except (TypeError, ValueError):
                total += 1
    return total


def read_touched(project):
    """Entries of the touched-files log (malformed lines skipped)."""
    path = touched_log_path(project)
    if not os.path.isfile(path):
        return []
    out = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _hook_payload(a):
    raw = ""
    if getattr(a, "input", None):
        raw = read_text(a.input)
    else:
        try:
            raw = sys.stdin.read()
        except (OSError, IOError, ValueError):
            raw = ""
    raw = raw.strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"_raw": raw[:2000]}
    except (RecursionError, MemoryError):
        # brackets nested so deep that Python cannot read them (about 1,000 levels on Python 3.11): no tool input
        # looks like that; the caller answers as for a hook that failed, never with silence
        return {"_raw": raw[:2000], "_unreadable": "the tool input is nested too deep to read"}
    return obj if isinstance(obj, dict) else {}


def _hook_answer(call, decision, reason, event):
    """Print the decision in the host's format. allow prints nothing (or an empty object where the host wants
    JSON): an explicit allow would skip the host's own permission prompts, and these hooks only ever narrow what
    an agent may do. Antigravity is the one host whose answer must hold a decision: its "allow" does not approve
    the call, it passes it on to the next hook and Antigravity's own permission rules."""
    if decision == "allow":
        if call.format == "claude" and getattr(call, "approved", ""):
            # 7.1: the one explicit allow (see _decide_readonly): read-only Python of a read-only role
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                                     "permissionDecisionReason": call.approved}}))
            return
        if call.format == "gemini":
            print("{}")
        elif call.format == "antigravity":
            # Antigravity wants a decision in every answer: "allow" hands the call on to its next hook and its own
            # permission rules (antigravity.google/docs/hooks); it is not "auto_approve", which would skip a prompt
            print(json.dumps({"decision": "allow"}))
        return
    if call.answer == "claude":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                                 "permissionDecisionReason": reason}}))
    elif call.answer == "goose":
        # Goose: the one way to deny (an "ask" has become a deny before this: _resolve_ask)
        print(json.dumps({"decision": "block", "reason": reason}))
    elif call.format == "copilot":
        print(json.dumps({"permissionDecision": decision, "permissionDecisionReason": reason}))
    elif call.format == "cursor":
        print(json.dumps({"permission": decision, "user_message": reason, "agent_message": reason}))
    elif call.format == "gemini":
        print(json.dumps({"decision": "deny", "reason": reason}))
    elif call.format == "antigravity":
        # "force_ask" always asks the human; plain "ask" would be skipped by an earlier "Always Allow"
        print(json.dumps({"decision": "deny" if decision == "deny" else "force_ask", "reason": reason}))
    else:
        # generic hosts: a non-zero exit with the reason on stderr is the common "block" convention
        sys.stderr.write(reason + "\n")
        if decision == "deny":
            sys.exit(2)


def _hook_failed_answer(agent, event, what, unreadable=False):
    """What `uak hook` prints when it could not judge a call (an input it cannot read, an error of its own). Before
    a tool call, a host that can ask the human gets a question, so a wall never goes away in silence (Claude Code and
    Copilot: ask; Antigravity: force_ask). Gemini CLI and Antigravity always get one JSON object ("{}" here for
    Gemini CLI and for the other events: with no way to ask, a deny would stop every call). Cursor and unknown hosts
    get nothing, as before: the call goes on. unreadable: the input itself cannot be read (nested too deep), which
    no honest call is; hosts that cannot ask get a deny for that one call."""
    spec = HOOK_AGENTS.get(agent) or HOOK_AGENTS["generic"]
    fmt = spec["format"]
    answer, can_ask = spec.get("answer") or fmt, bool(spec.get("native_ask"))
    reason = ("AgentKit's hook could not check this call (%s); the details are in AgentKit/.local/hooks.log. Nothing "
              "was checked against the project's rules, so the human decides. If this keeps coming, run `uak problems` "
              "and give the file to whoever maintains the kit." % what)
    # 9.9: a host with Claude's or Goose's answer that cannot ask (Codex, Goose) is treated as Gemini CLI and Cursor
    # are: a deny for the one call that cannot be read, nothing otherwise
    no_ask = answer in ("claude", "goose") and not can_ask
    if unreadable and event == "pre-tool" and (fmt in ("gemini", "cursor") or no_ask):
        reason = ("AgentKit's hook could not read this call (%s), so it cannot check it against the project's "
                  "rules. Send the call again with a plain input." % what)
        if answer == "claude":
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": reason}}))
        elif answer == "goose":
            print(json.dumps({"decision": "block", "reason": reason}))
        else:
            print(json.dumps({"decision": "deny", "reason": reason} if fmt == "gemini" else
                             {"permission": "deny", "user_message": reason, "agent_message": reason}))
    elif event == "pre-tool" and answer == "claude" and can_ask:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                                 "permissionDecisionReason": reason}}))
    elif event == "pre-tool" and fmt == "copilot":
        print(json.dumps({"permissionDecision": "ask", "permissionDecisionReason": reason}))
    elif event == "pre-tool" and fmt == "antigravity":
        print(json.dumps({"decision": "force_ask", "reason": reason}))
    elif fmt == "cursor" and event == "prompt":
        print('{"continue": true}')
    elif fmt in EMPTY_JSON_FORMATS:
        print("{}")
    sys.stdout.flush()


def _resolve_ask(call, decision, reason, readonly=False):
    """Hosts without a native "ask" decision: ask becomes a deny that says how to get the human's yes, and a shell
    command carrying HUMAN_OK_MARKER (POSIX `UAK_HUMAN_OK=1`, PowerShell `$env:UAK_HUMAN_OK=1;`, or cmd `set
    UAK_HUMAN_OK=1 &&`) is allowed and logged as an override. Read-only roles can never self-override (M17)."""
    if decision != "ask" or call.native_ask:
        return decision, reason, False
    if readonly or getattr(call, "subagent_readonly", False):
        return "deny", reason + (
            " This host cannot prompt the human from a hook, and read-only roles cannot override this check: "
            "report what you need to the Director or the human in chat."), False
    if call.kind == "shell" and (getattr(call, "human_ok", False) or _strip_human_ok_prefix(call.command)[0]):
        return "allow", "", True
    if call.kind == "shell":
        if _is_powershell_call(call):
            pfx_hint = "`$env:%s; ` (PowerShell) or `%s ` (bash)" % (HUMAN_OK_MARKER, HUMAN_OK_MARKER)
        elif IS_WINDOWS:
            pfx_hint = "`%s ` (bash), `$env:%s; ` (PowerShell), or `set %s && ` (cmd)" % (
                HUMAN_OK_MARKER, HUMAN_OK_MARKER, HUMAN_OK_MARKER)
        else:
            pfx_hint = "`%s `" % HUMAN_OK_MARKER
        reason += (" This host cannot prompt the human from a hook, so ask them in chat; when they say yes, run the "
                   "command again with %s in front of it (the hook records that override)." % pfx_hint)
    elif "Spawning extra agents" in reason:
        reason += (" This host cannot prompt the human from a hook, so ask them in chat; use an installed uak-* "
                   "specialist, or set \"Spawning extra agents\" to Always allow on the Project rules page of the "
                   "UE AgentKit app (or run setup with --spawn-agents always).")
    else:
        # raising the autonomy level only helps where the reason is the autonomy level (.uproject, Config/ ini)
        reason += (" This host cannot prompt the human from a hook, so ask them in chat: they can make the change "
                   "themselves%s." % (", or raise the autonomy level in AgentKit setup so this no longer needs a "
                                      "yes" if "autonomy level" in reason else ""))
    return "deny", reason, False


def _session_answer(call, text):
    if call.answer == "claude":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    elif call.answer == "goose":
        pass        # Goose's SessionStart hook only watches: it cannot add to the session, and stdout is not read
    elif call.format == "copilot":
        print(json.dumps({"additionalContext": text}))
    elif call.format == "cursor":
        print(json.dumps({"additional_context": text}))
    elif call.format == "gemini":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    elif call.format == "antigravity":
        print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]}))
    else:
        print(text)


def start_folder_note(project, cwd):
    """A sentence for the session-start text when the session was not started in the folder AgentKit was set up for
    (the workspace): paths in the rules are written from that folder. "" when cwd is that folder or unknown."""
    if not cwd or not os.path.isdir(cwd):
        return ""
    ws = os.path.realpath(os.path.join(project.dir, str(cfg_get(project.config, "workspace") or ".")))
    here = os.path.realpath(cwd)
    if os.path.normcase(here) == os.path.normcase(ws):
        return ""
    proj_real = os.path.realpath(project.dir)
    ws_nc = os.path.normcase(ws).rstrip(os.sep)
    proj_nc = os.path.normcase(proj_real).rstrip(os.sep)
    here_nc = os.path.normcase(here).rstrip(os.sep)
    inside_ws = here_nc == ws_nc or here_nc.startswith(ws_nc + os.sep)
    inside_proj = here_nc == proj_nc or here_nc.startswith(proj_nc + os.sep)
    extra = ""
    if not inside_ws and not inside_proj:
        eng = project.engine_root_hint()
        if eng and os.path.isdir(eng):
            eng_nc = os.path.normcase(os.path.realpath(eng)).rstrip(os.sep)
            if here_nc == eng_nc or here_nc.startswith(eng_nc + os.sep):
                extra = (" (inside the Unreal Engine folder; e.g. launched from the editor or Unreal Assistant "
                         "panel - run project commands from %s)" % ws)
    return ("This session was started in %s, not in %s, the folder AgentKit was set up for%s: paths in AGENTS.md "
            "and the rules are written from %s." % (here, ws, extra, ws))


def _uak_cmd_path(project, cwd=None):
    """Project-relative launcher path (`AgentKit/tools/uak`, or `<proj>/AgentKit/tools/uak` from a parent workspace)."""
    base = os.path.join(project.agentkit_dir, "tools", "uak")
    if cwd:
        try:
            rel = os.path.relpath(base, cwd).replace("\\", "/")
            if rel and not rel.startswith(".."):
                return rel
        except ValueError:
            pass
    return "AgentKit/tools/uak"


def _session_context(project, session=None, crashes=None, cwd=None):
    """Short context for the start of a session: what the hooks enforce, delegation, VCS login, editor state, new
    crashes since the last session, the task timer. Its first line is the sign that the hooks run at all: the
    instructions tell an agent that did not get it to stop and tell the human (hooks load only in some folders)."""
    session = load_session(project) if session is None else session
    uak_bin = _uak_cmd_path(project, cwd)
    lines = ["UE AgentKit %s hooks are active for this project." % UAK_VERSION]
    note = start_folder_note(project, cwd)
    if note:
        lines.append(note)
    if shown_crashes(crashes):
        lines.append("NEW CRASH not looked at yet: %s. Run `%s logs --crash` first (error and call stack; it marks "
                     "them seen) and tell the human before anything else." % ("; ".join(crash_lines(crashes)), uak_bin))
    delegation = str(cfg_get(project.config, "delegation") or "flexible")
    autonomy = str(cfg_get(project.config, "autonomy") or "balanced")
    spawn_agents = str(cfg_get(project.config, "spawn_agents") or "ask").strip().lower()
    if spawn_agents not in ("never", "ask", "always"):
        spawn_agents = "ask"
    spawn_note = (
        "always (in-workspace extra subagents allowed without asking; isolated branch/worktree clones still ask)"
        if spawn_agents == "always" else
        ("never (only installed uak-* specialists allowed)" if spawn_agents == "never" else
         "ask (ask before spawning extra non-roster subagents)"))
    guide, local = root_guide(project)
    if local:
        lines.append("Delegation: %s. Autonomy: %s. Spawning extra agents: %s. AgentKit's guide for this project is %s "
                     "(the team's AGENTS.md does not hold it): read it first, and %s before non-trivial work."
                     % (delegation, autonomy, spawn_note, guide, os.path.join("AgentKit", "custom", "notes.md")))
    else:
        lines.append("Delegation: %s. Autonomy: %s. Spawning extra agents: %s. Read AGENTS.md and %s before "
                     "non-trivial work."
                     % (delegation, autonomy, spawn_note, os.path.join("AgentKit", "custom", "notes.md")))
    rules = effective_rules(project)
    off = [r for r in HOOK_RULE_IDS if not rules["states"].get(r, True)]
    if not off:
        lines.append("Hooks deny edits to binary assets, build products, Saved/, engine files and AgentKit's generated "
                     "files, ask before a version control command that publishes or throws work away (and before one "
                     "they do not know to be harmless), and log touched files (`%s touched`)." % uak_bin)
    else:
        lines.append("Hooks enforce the project's active rules and log touched files (`%s touched`); switched off "
                     "for this project: %s (`%s rules` lists what is active)."
                     % (uak_bin, ", ".join(hook_rule_name(r) for r in off), uak_bin))
    if any(rules["lists"].get(k) for k in CUSTOM_RULE_LISTS):
        lines.append("Owner project rules are active (`%s rules` lists never-touch/ask-first paths and commands; "
                     "prompts from them are intentional, not kit bugs)." % uak_bin)
    if project.config_error:
        # 7.1: said at the start, not only when the first change is asked about
        lines.append("AgentKit/project.json cannot be read (%s): until the human re-runs AgentKit setup, the hooks "
                     "ask the human before every change, and the delegation and autonomy named above are guesses. "
                     "Tell the human first." % project.config_error)
    vcs = project_vcs_kind(project)
    if vcs == "perforce":
        state, text = p4_login_state(project.dir)
        if state == "expired":
            lines.append("Perforce login is NOT valid (%s): ask the human to run `p4 login` before any checkout." % text)
        elif state == "ok":
            lines.append("Perforce login valid.")
    if project.uproject:
        st = editor_state(project)
        lines.append("Editor: %s.%s" % ("running (pid %s)" % ", ".join(str(x) for x in st.pids) if st.running
                                        else "not running",
                                        " Never start a headless editor beside it." if st.running else ""))
    try:
        entries = read_touched(project)
        if entries:
            lines.append("Touched-files log holds %d entries (last %s)." % (len(entries), entries[-1].get("t", "?")))
    except (OSError, IOError):
        pass
    if overlay_on(project):
        # 6.3: the status line is asked for here (and in the role files), not in the root guide, which has no room
        lines.append("The owner watches the overlay window. At the start of each step of a task run `%s now "
                     "\"<what, 3 to 8 plain words>\" --why \"<why, up to 12 plain words>\"` (no file paths, no "
                     "jargon; not for every file, not for a quick answer)." % uak_bin)
    lines.append("Task timer: %s. Start a new task with `%s start \"<task name>\"`; `%s touched --summary` "
                 "gives the time and specialist runs for the report."
                 % ("since %s" % session["task_started"] if session.get("task_started") else "starts now",
                    uak_bin, uak_bin))
    try:
        last = handoff_line(project, session)
        if last:
            lines.append(last)
    except (OSError, IOError, ValueError):
        pass
    return " ".join(lines)


def compaction_context(project, session, crashes):
    """What an agent gets right after its conversation was summarized: the generated must-follow digest
    (AgentKit/tools/digest.md), then the current task, its changelist, crashes nobody has looked at, open items."""
    digest_path = os.path.join(project.agentkit_dir, "tools", "digest.md")
    guide = root_guide(project)[0]
    uak_bin = _uak_cmd_path(project)
    try:
        digest = read_text(digest_path).strip()
    except (OSError, IOError):
        digest = ("UE AgentKit reminder: the conversation was summarized. Re-read %s before you go on: the "
                  "rules there still apply in full." % guide)
    lines = [digest, ""]
    task = session.get("task_name") or "unnamed task"
    state = "Current task: %s" % task
    if session.get("task_started"):
        summary = touched_summary(project, [e for e in read_touched(project)
                                            if str(e.get("t", "")) >= session["task_started"]], session)
        state += " (started %s, %s)" % (session["task_started"], summary["elapsed"])
    cl = session.get("task_cl") if isinstance(session.get("task_cl"), dict) else None
    if cl and cl.get("number"):
        state += "; task changelist %s (`p4 edit -c %s FILE`)" % (cl["number"], cl["number"])
    lines.append(state + ".")
    if shown_crashes(crashes):
        lines.append("NEW CRASH not looked at yet: %s. Run `%s logs --crash` first." % (
            "; ".join(crash_lines(crashes)), uak_bin))
    items = _open_items(session)
    if items:
        lines.append("Open items: %s." % "; ".join("%d) %s" % (i, it["text"]) for i, it in enumerate(items, 1)))
    lines.append("Full rules: %s. This reminder: AgentKit/tools/digest.md. Handoff note: `%s handoff`." % (
        guide, uak_bin))
    # the same sign as at session start: this text comes from the session-start hook, so the hooks run
    lines.append("UE AgentKit %s hooks are active for this project (this reminder came from them)." % UAK_VERSION)
    return "\n".join(lines)


LOCAL_GUIDE_NAME = "AGENTS.local.md"


def root_guide(project):
    """(path, local): the root guide setup wrote, as agents name it from the folder they are opened in.
    AgentKit/AGENTS.local.md when AgentKit's files are local and setup wrote its guide there (the team's AGENTS.md is
    in version control: AgentKit/manifest.json records the file), else AGENTS.md."""
    full = os.path.join(project.agentkit_dir, LOCAL_GUIDE_NAME)
    try:
        # 7.1: also with shared files or no version control, where setup writes its guide there when the root
        # AGENTS.md is a link to a file outside the project (the manifest's record is the sign in every mode)
        local = (os.path.isfile(full) and
                 os.path.normcase(os.path.normpath(full)) in kit_files(project))
    except (OSError, IOError, ValueError, TypeError, AttributeError):
        local = False
    if not local:
        return "AGENTS.md", False
    try:
        ws = os.path.join(project.dir, str(cfg_get(project.config, "workspace") or "."))
        rel = os.path.relpath(full, ws).replace(os.sep, "/")
    except ValueError:
        rel = ""
    return (rel if rel and not rel.startswith("..") else "AgentKit/" + LOCAL_GUIDE_NAME), True


def project_vcs_kind(project):
    """The version control AgentKit setup recorded for this project (AgentKit/project.json "vcs.kind": it also knows
    a Perforce workspace found through `p4 info`, without any marker file), else what marker files show."""
    kind = str(cfg_get(project.config, "vcs.kind") or "").strip().lower()
    if kind in ("perforce", "git", "plastic"):
        return kind
    # "none" at setup (or --vcs none): only a marker file added since counts, not P4PORT/P4CLIENT in the environment
    return detect_vcs_kind(project.dir, use_env=(kind != "none"))


LOCAL_P4IGNORE = ".agentkit.p4ignore"


def project_vcs_files(project):
    """Where AgentKit's own files live: "local" when setup keeps them on this computer (AgentKit/project.json
    "vcs.files", the setup choice vcs_files: never added, checked out or submitted), "shared" under team version
    control otherwise, "none" without version control."""
    if project_vcs_kind(project) == "none":
        return "none"
    return "local" if str(cfg_get(project.config, "vcs.files") or "").strip().lower() == "local" else "shared"


def kit_files(project):
    """Normalized absolute paths of the files AgentKit/manifest.json says AgentKit created (entries of kind "file", or
    of a file it created), relative to its "workspace", cached on the project. In local mode these, and everything in
    the AgentKit folder, stay on this computer. An entry in a file that was already there (a plugin entry in the
    .uproject, an ini key, a block in the team's AGENTS.md) never makes that file AgentKit's."""
    cached = getattr(project, "_kit_files", None)
    if cached is not None:
        return cached
    out = set()
    data = load_json_or(os.path.join(project.agentkit_dir, "manifest.json"), {})
    ws = data.get("workspace") if isinstance(data, dict) else None
    base = os.path.join(project.dir, ws if isinstance(ws, str) and ws else ".")
    for e in (data.get("entries") if isinstance(data, dict) and isinstance(data.get("entries"), list) else []):
        path = e.get("path") if isinstance(e, dict) else None
        if not (isinstance(e, dict) and (e.get("kind") == "file" or e.get("created_file") is True)):
            continue
        if isinstance(path, str) and path:
            full = path if os.path.isabs(path) else os.path.join(base, *path.split("/"))
            out.add(os.path.normcase(os.path.normpath(full)))
    project._kit_files = out
    return out


# the folders of the agents' own role files (subagents), as setup's adapters name them: when the manifest cannot be
# read, a uak-* file in one of them still counts as generated
_AGENT_FILE_RX = _rx(r"(?:^|/)\.[a-z]+/(?:agents|droids)/uak-[a-z0-9-]+(?:\.agent)?\.(?:md|toml)$", re.I)


def kit_whole_files(project):
    """Normalized absolute paths of the whole files setup generated outside the AgentKit folder (manifest entries of
    kind "file": every agent's role files, skills and rule files), cached on the project. Those inside AgentKit/ and
    the kit's plugins have rules of their own. Without a readable manifest: the agents' uak-* role files found on
    disk (_AGENT_FILE_RX), so the files that carry the roles' limits are always known."""
    cached = getattr(project, "_kit_whole_files", None)
    if cached is not None:
        return cached
    out = set()
    data = load_json_or(os.path.join(project.agentkit_dir, "manifest.json"), None)
    ws = data.get("workspace") if isinstance(data, dict) else None
    base = os.path.join(project.dir, ws if isinstance(ws, str) and ws else
                        str(cfg_get(project.config, "workspace") or "."))
    entries = data.get("entries") if isinstance(data, dict) else None
    if isinstance(entries, list):
        for e in entries:
            path = e.get("path") if isinstance(e, dict) and e.get("kind") == "file" else None
            if isinstance(path, str) and path and not os.path.isabs(path):
                out.add(os.path.normcase(os.path.normpath(os.path.join(base, *path.split("/")))))
    else:
        try:
            for top in sorted(os.listdir(base)):
                for sub in ("agents", "droids"):
                    folder = os.path.join(base, top, sub)
                    if top.startswith(".") and os.path.isdir(folder):
                        for name in os.listdir(folder):
                            if _AGENT_FILE_RX.search("%s/%s/%s" % (top, sub, name)):
                                out.add(os.path.normcase(os.path.normpath(os.path.join(folder, name))))
        except (OSError, IOError):
            pass
    kit = os.path.normcase(os.path.normpath(project.agentkit_dir)) + os.sep
    out = set(x for x in out if not x.startswith(kit))
    project._kit_whole_files = out
    return out


def is_kit_file(project, path):
    """True when `path` (project-relative or absolute) is one of AgentKit's own files: in the AgentKit folder or
    recorded in AgentKit/manifest.json."""
    full = os.path.normcase(os.path.normpath(path if os.path.isabs(path) else
                                             os.path.join(project.dir, *path.replace("\\", "/").split("/"))))
    kit = os.path.normcase(os.path.normpath(project.agentkit_dir))
    return full == kit or full.startswith(kit + os.sep) or full in kit_files(project)


def _p4_config_file(start, settings):
    """The P4CONFIG file p4 reads from `start`, or None: P4CONFIG names it (the environment, else `p4 set`, on Windows
    usually the registry), searched from `start` upwards. With P4CONFIG unset p4 reads no such file, so a .p4config or
    p4config.txt lying there is never taken for one."""
    for _value, note in (settings or {}).values():
        m = re.match(r"config\s+'(.+)'$", note or "", re.I)
        if m and os.path.isfile(m.group(1)):
            return os.path.normpath(m.group(1))
    name = os.environ.get("P4CONFIG") or ((settings or {}).get("P4CONFIG") or ("", ""))[0]
    if not name or name.lower() == "noconfig":
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, name)):
            return os.path.join(d, name)
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def p4ignore_setting(project):
    """(value, source, config file) of the P4IGNORE value p4 uses here, in p4's own order: the P4CONFIG file p4 reads
    ("config"), the environment ("env"), else `p4 set` (the registry or p4 enviro file: "set"). p4 itself is asked
    (`p4 set`, a local query that never contacts the server), so where P4CONFIG and P4IGNORE come from is p4's own
    answer. value is "" when unset, or None when it cannot be read (p4 missing or UAK_OFFLINE, and neither a P4CONFIG
    named in the environment nor the environment has it)."""
    settings = None
    offline = os.environ.get("UAK_OFFLINE", "").strip().lower() not in ("", "0", "false", "no", "off")
    if which("p4") and not offline:
        try:
            env = dict(os.environ, PWD=project.dir)
            proc = subprocess.run(["p4", "set"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8,
                                  cwd=project.dir, env=env, **_quiet({}))
            if proc.returncode == 0:
                settings = {}
                raw = proc.stdout
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    text = raw.decode("mbcs" if IS_WINDOWS else "latin-1", "replace")
                for line in text.splitlines():
                    m = re.match(r"^(P4\w+)=(.*?)(?:\s+\(((?:config|set|enviro)[^)]*)\))?\s*$", line.strip(), re.I)
                    if m:
                        settings[m.group(1).upper()] = (m.group(2).strip(), (m.group(3) or "").strip())
        except (OSError, subprocess.SubprocessError):
            settings = None
    if settings is not None:
        value, note = settings.get("P4IGNORE", ("", ""))
        if (note or "").lower().startswith("config"):
            return value, "config", _p4_config_file(project.dir, settings) or "your P4CONFIG file"
        if os.environ.get("P4IGNORE"):
            return os.environ["P4IGNORE"], "env", None
        return value, "set", None
    cfg = _p4_config_file(project.dir, None)
    if cfg:
        try:
            with open(cfg, encoding="utf-8", errors="replace") as f:
                m = re.search(r"^\s*P4IGNORE\s*=\s*(.*?)\s*$", f.read(), re.M)
        except OSError:
            m = None
        if m and m.group(1):
            return m.group(1), "config", cfg
    if os.environ.get("P4IGNORE"):
        return os.environ["P4IGNORE"], "env", None
    return None, "set", None


def detect_vcs_kind(start_dir, use_env=True):
    """perforce | git | plastic | none, from marker files up the tree (no p4 call)."""
    d = os.path.abspath(start_dir)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return "git"
        if os.path.isdir(os.path.join(d, ".plastic")):
            return "plastic"
        for name in (os.environ.get("P4CONFIG") or ".p4config", ".p4config", "p4config.txt"):
            if os.path.isfile(os.path.join(d, name)):
                return "perforce"
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    if use_env and (os.environ.get("P4CLIENT") or os.environ.get("P4PORT")):
        return "perforce"
    return "none"


_P4_OFFLINE_RX = _rx(r"connect to server failed|tcp connect|connection refused|unable to connect|timed out|"
                            r"perforce client error", re.I)


def _p4_env(cwd):
    """Environment for a p4 run in `cwd`: p4 honours PWD when set (Git Bash sets it to a POSIX path),
    so setting PWD to the real folder ensures p4 finds the project's P4CONFIG."""
    env = dict(os.environ)
    if cwd:
        env["PWD"] = os.path.abspath(cwd)
    return env


def p4_login_state(cwd):
    """("ok"|"expired"|"unknown", text) from `p4 login -s`, never changing anything; 8 second cap."""
    if os.environ.get("UAK_OFFLINE", "").strip().lower() not in ("", "0", "false", "no", "off"):
        return "unknown", "UAK_OFFLINE is set"
    if not which("p4"):
        return "unknown", "p4 not on PATH"
    try:
        proc = subprocess.run(["p4", "login", "-s"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8,
                              cwd=cwd, env=_p4_env(cwd), **_quiet({}))
    except (OSError, subprocess.SubprocessError) as exc:
        return "unknown", "p4 login -s did not run (%s)" % exc
    full = " ".join(x.strip() for x in (proc.stderr.decode("utf-8", "replace") +
                                        proc.stdout.decode("utf-8", "replace")).splitlines() if x.strip())
    text = full[:200]           # shortened for messages; matching uses the whole output
    if proc.returncode == 0:
        return "ok", text
    if _P4_OFFLINE_RX.search(full):
        return "unknown", text
    return "expired", text or "exit code %s" % proc.returncode


HOOK_TIME_LIMIT = 12.0          # seconds one pre-tool answer may take; the agents' hook files give a hook 20
HOOK_TOO_SLOW = ("it took more than %g seconds to read: the command line is too long or too tangled; split it into "
                 "shorter commands")


class HookTimeout(Exception):
    """The hook did not get to an answer within its time (hook_deadline)."""


def hook_time_limit():
    """HOOK_TIME_LIMIT, or the shorter time UAK_HOOK_TIME_LIMIT names (the tests set it; it can only shorten)."""
    try:
        return min(HOOK_TIME_LIMIT, max(0.05, float(os.environ.get("UAK_HOOK_TIME_LIMIT") or HOOK_TIME_LIMIT)))
    except ValueError:
        return HOOK_TIME_LIMIT


def hook_deadline(seconds, late):
    """Start the clock for one pre-tool answer; returns the function that stops it. An agent ends a hook that is not
    done within its own limit and then runs the tool unchecked, so a call the hook cannot finish reading must end in
    an answer of its own before that. With interval timers (Linux, macOS) the alarm raises HookTimeout in the middle
    of whatever runs, a long pattern match included. Without them (Windows) a timer thread calls late(), which
    answers and ends the process; it gets its turn between Python steps, not inside one long pattern match."""
    if hasattr(signal, "setitimer") and hasattr(signal, "SIGALRM") and \
            threading.current_thread() is threading.main_thread():
        def on_alarm(_signum, _frame):
            raise HookTimeout(HOOK_TOO_SLOW % seconds)

        try:
            before = signal.signal(signal.SIGALRM, on_alarm)
            signal.setitimer(signal.ITIMER_REAL, seconds)
        except (ValueError, OSError):
            before = None
        if before is not None or signal.getsignal(signal.SIGALRM) is on_alarm:
            def stop():
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, before if before is not None else signal.SIG_DFL)
            return stop
    timer = threading.Timer(seconds, late)
    timer.daemon = True
    timer.start()
    return timer.cancel


