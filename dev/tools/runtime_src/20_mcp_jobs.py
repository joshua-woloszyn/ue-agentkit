# ---------------------------------------------------------------------------
# MCP client (Streamable HTTP)
# ---------------------------------------------------------------------------

class McpError(Exception):
    def __init__(self, message, code=None, data=None, http_status=None):
        Exception.__init__(self, message)
        self.message = message
        self.code = code
        self.data = data
        self.http_status = http_status


class McpUnreachable(McpError):
    """Nothing usable answers at the editor's address. hint: what to do about it, when it is not the usual "is the
    editor running?" (mcp_unreachable_hint)."""
    hint = None


class McpDropped(McpUnreachable):
    """The connection broke while the editor was answering: it was closed, or it crashed (a script or tool call
    can do that). Not a kit error."""
    hint = ("The editor was closed or crashed during the call: check `uak logs --crash`, and ask the human before "
            "the editor is started again.")


class McpTimeout(McpError):
    """The editor took the connection but did not answer in time (exit code 124, like uak's other timeouts)."""


def mcp_error_exit(err):
    """The exit code for an MCP error that reaches the top of a command: 3 when nothing usable answers, 124 for a
    timeout, 1 for an error the server sent."""
    if isinstance(err, McpUnreachable):
        return EXIT_ENV
    return EXIT_TIMEOUT if isinstance(err, McpTimeout) else EXIT_FAIL


def _parse_json_messages(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    raw = raw.strip()
    if not raw:
        return []
    try:
        obj = json.loads(raw)
    except ValueError:
        return []
    if isinstance(obj, list):
        return [m for m in obj if isinstance(m, dict)]
    return [obj] if isinstance(obj, dict) else []


def _is_response(msg):
    return isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg)


def _request_ids(payload):
    msgs = payload if isinstance(payload, list) else [payload]
    return [m.get("id") for m in msgs
            if isinstance(m, dict) and "method" in m and m.get("id") is not None]


def _find_response(msgs, rid):
    for m in msgs:
        if _is_response(m) and m.get("id") == rid:
            return m
    for m in msgs:
        if _is_response(m) and m.get("id") is None and "error" in m:
            return m
    return None


class McpClient(object):
    """Minimal MCP client over Streamable HTTP.

    POSTs JSON-RPC, accepts application/json and text/event-stream responses, keeps the
    Mcp-Session-Id from initialize, sends MCP-Protocol-Version once negotiated, re-initializes
    once on HTTP 404 (expired session) and copes with stateless servers.
    """

    def __init__(self, url, timeout=30.0, client_name="uak", handshake_timeout=None):
        try:
            _urlreq.Request                 # loads urllib here, on first use (see _Later)
        except ImportError:  # pragma: no cover
            raise UakError("urllib is unavailable in this Python", EXIT_ENV)
        self.url = url
        self.timeout = timeout
        # initialize and tools/list are answered at once by a server that is alive: they never wait as long as a
        # tool call may (a build, a test run), so an editor that took the connection and then says nothing (busy,
        # or waiting at a dialog box) is noticed in seconds
        self.handshake_timeout = min(float(timeout), 10.0 if handshake_timeout is None else
                                     max(1.0, float(handshake_timeout)))
        self.client_name = client_name
        self.session_id = None
        self.protocol_version = None
        self.server_info = None
        self.initialized = False
        self.stateless = False
        self.on_message = None
        self._next = 0
        self._lock = threading.Lock()
        # never route localhost through a system proxy
        self._opener = _urlreq.build_opener(_urlreq.ProxyHandler({}))

    def next_id(self):
        with self._lock:
            self._next += 1
            return self._next

    def _headers(self):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            h["MCP-Protocol-Version"] = self.protocol_version
        token = os.environ.get("UAK_BRIDGE_TOKEN", "").strip()
        if token:       # an AgentKitBridge started with UAK_BRIDGE_TOKEN requires it (native MCP ignores it)
            h["Authorization"] = "Bearer " + token
        return h

    def post(self, payload, timeout=None, on_message=None, expect_ids=None):
        """POST one message or a batch. Returns (HTTP status, lower-cased headers, messages).

        For 2xx responses every message is passed to on_message as it arrives (SSE streams
        are read incrementally and closed once all expect_ids have a response).
        """
        body = json.dumps(payload).encode("utf-8")
        req = _urlreq.Request(self.url, data=body, headers=self._headers())
        wait = float(timeout or self.timeout)
        deadline = time.time() + wait           # one deadline for the whole answer, whatever arrives in between
        slow = ("the editor's MCP server at %s took the connection but did not answer within %d s: the editor may "
                "be busy, or waiting at a dialog box" % (self.url, int(round(wait))))
        try:
            resp = self._opener.open(req, timeout=wait)
        except _urlerr.HTTPError as e:
            try:
                raw = e.read()
            except Exception:
                raw = b""
            hdrs = dict((k.lower(), v) for k, v in (e.headers.items() if e.headers else []))
            return e.code, hdrs, _parse_json_messages(raw)
        except _urlerr.URLError as e:
            if isinstance(getattr(e, "reason", None), socket.timeout):
                raise McpTimeout(slow)
            raise McpUnreachable("cannot reach the editor MCP server at %s (%s)" % (self.url, getattr(e, "reason", e)))
        except socket.timeout:
            raise McpTimeout(slow)
        except (OSError, ValueError) as e:
            raise McpUnreachable("cannot reach the editor MCP server at %s (%s)" % (self.url, e))
        except Exception as e:  # noqa: BLE001 - http.client errors: the answer's first line was cut off or is no HTTP
            if type(e).__module__ != "http.client":
                raise
            raise McpDropped("the editor's MCP server at %s closed the connection before it answered (%s)"
                             % (self.url, type(e).__name__))
        def recv(read):
            """One read from the answer. A connection that breaks here (ConnectionResetError, http.client's
            IncompleteRead) means the editor was closed or crashed in the middle of the call."""
            try:
                return read()
            except socket.timeout:
                raise McpTimeout(slow)
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, OSError) and type(e).__module__ != "http.client":
                    raise
                raise McpDropped("the editor's MCP server at %s closed the connection while it was answering (%s)"
                                 % (self.url, type(e).__name__))

        try:
            status = resp.getcode()
            hdrs = dict((k.lower(), v) for k, v in resp.headers.items())
            ctype = hdrs.get("content-type", "").lower()
            if "text/event-stream" in ctype:
                msgs = self._read_sse(lambda: recv(resp.readline), expect_ids, on_message, deadline, slow)
            else:
                msgs = _parse_json_messages(recv(resp.read))
                if on_message is not None:
                    for m in msgs:
                        on_message(m)
            return status, hdrs, msgs
        finally:
            resp.close()

    @staticmethod
    def _read_sse(readline, expect_ids, on_message, deadline=None, slow="timed out waiting for the editor MCP server"):
        msgs = []
        pending = set(expect_ids or [])
        data_lines = []

        def flush():
            if not data_lines:
                return False
            data = "\n".join(data_lines)
            del data_lines[:]
            for m in _parse_json_messages(data):
                msgs.append(m)
                if on_message is not None:
                    on_message(m)
                if _is_response(m):
                    pending.discard(m.get("id"))
            return bool(expect_ids) and not pending

        while True:
            # the socket's own timeout starts again with every line, also a keep-alive comment (": ping"), so a
            # stream that only pings would be waited on for ever
            if deadline is not None and expect_ids and time.time() > deadline:
                raise McpTimeout(slow)
            line = readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            if text == "":
                if flush():
                    return msgs
                continue
            if text.startswith(":"):
                continue
            field, _, value = text.partition(":")
            if value.startswith(" "):
                value = value[1:]
            if field == "data":
                data_lines.append(value)
        flush()
        return msgs

    def initialize(self):
        rid = self.next_id()
        msg = {"jsonrpc": "2.0", "id": rid, "method": "initialize",
               "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {},
                          "clientInfo": {"name": self.client_name, "version": UAK_VERSION}}}
        self.session_id = None
        self.protocol_version = None
        status, hdrs, msgs = self.post(msg, timeout=self.handshake_timeout, expect_ids=[rid])
        resp = _find_response(msgs, rid)
        if resp is None or "error" in resp:
            code = (resp or {}).get("error", {}).get("code") if resp else None
            if status in (400, 404, 405) or code == -32601:
                # stateless server: no initialize handshake needed
                self.stateless = True
                self.initialized = True
                return None
            if resp is None and 200 <= status < 300:
                # a web page, an empty answer, text that is no JSON-RPC answer: not an MCP server at all
                port = re.search(r":(\d+)(?:/|$)", self.url)
                err = McpUnreachable("something answers at %s, but it is not the editor's MCP server (HTTP %d, no "
                                     "MCP answer): another program may be using this port" % (self.url, status),
                                     http_status=status)
                err.hint = ("Find out what listens on port %s (another editor, another tool) and close it, or give "
                            "the editor link another port: re-run AgentKit setup with --editor-port N (N is a free "
                            "port), then restart the editor." % (port.group(1) if port else "of that address"))
                raise err
            if status == 401:
                # 7.1: the bridge asks for its shared secret; say what to do instead of "initialize failed"
                has = bool(os.environ.get("UAK_BRIDGE_TOKEN", "").strip())
                err = McpUnreachable("the editor link at %s asks for a shared secret (the editor was started with "
                                     "UAK_BRIDGE_TOKEN set) and %s" % (self.url, "the one this command sent is not "
                                     "the same" if has else "this command has none"), http_status=status)
                err.hint = ("Set UAK_BRIDGE_TOKEN to the editor's value in the terminal (or the agent program) that "
                            "runs this command, then try again. Agent programs that talk to the editor directly "
                            "do not send it by themselves: the README says what to do (\"A shared secret for the "
                            "editor link\"). To go without a secret, start the editor without UAK_BRIDGE_TOKEN.")
                raise err
            detail = (resp or {}).get("error", {}).get("message") if resp else ("HTTP %d" % status)
            raise McpError("initialize failed: %s" % detail, code=code, http_status=status)
        result = resp.get("result") or {}
        self.session_id = hdrs.get("mcp-session-id") or None
        self.protocol_version = result.get("protocolVersion") or None
        self.server_info = result.get("serverInfo")
        self.initialized = True
        try:
            self.notify("notifications/initialized")
        except McpError:
            pass
        return result

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        status, _, _ = self.post(msg)
        return status

    def request(self, method, params=None, timeout=None, _retry=True):
        if not self.initialized and method != "initialize":
            self.initialize()
        rid = self.next_id()
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        status, _, msgs = self.post(msg, timeout=timeout, on_message=self.on_message, expect_ids=[rid])
        if status == 404 and self.session_id and _retry:
            self.initialized = False  # session expired (editor restarted): start a new one
            self.initialize()
            return self.request(method, params, timeout, _retry=False)
        resp = _find_response(msgs, rid)
        if resp is None:
            raise McpError("no JSON-RPC response to %s (HTTP %d)" % (method, status), http_status=status)
        if "error" in resp:
            err = resp.get("error") or {}
            raise McpError("%s failed: %s" % (method, err.get("message", "error")), code=err.get("code"),
                           data=err.get("data"), http_status=status)
        return resp.get("result")

    def list_tools(self):
        tools = []
        cursor = None
        for _ in range(100):
            res = self.request("tools/list", {"cursor": cursor} if cursor else {},
                               timeout=self.handshake_timeout) or {}
            tools.extend(t for t in (res.get("tools") or []) if isinstance(t, dict))
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name, arguments=None, timeout=None):
        return self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout) or {}

    def close(self):
        """Best-effort DELETE of the session."""
        if not self.session_id:
            return
        try:
            req = _urlreq.Request(self.url, headers=self._headers(), method="DELETE")
            self._opener.open(req, timeout=2).close()
        except Exception:
            pass
        self.session_id = None


def tool_result_text(result):
    parts = []
    for item in (result or {}).get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text":
            parts.append(item.get("text") or "")
        elif kind == "resource" and isinstance(item.get("resource"), dict):
            parts.append(item["resource"].get("text") or "[resource %s]" % item["resource"].get("uri", ""))
        else:
            parts.append("[%s%s]" % (kind, (" " + item["mimeType"]) if item.get("mimeType") else ""))
    text = "\n".join(parts)
    if not text and (result or {}).get("structuredContent") is not None:
        text = json.dumps(result["structuredContent"], indent=2)
    return text


def unwrap_return_value(text):
    """Toolset calls return '{"ReturnValue": ...}'; show the value itself."""
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return text
    if isinstance(obj, dict) and len(obj) == 1:
        key = list(obj)[0]
        if key.lower() == "returnvalue":
            value = obj[key]
            return value if isinstance(value, str) else json.dumps(value, indent=2)
    return text


def parse_toolset_catalog(text):
    """list_toolsets returns lines '- <ToolsetName>: <description>'."""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*[-*]\s*([A-Za-z0-9_.]+)\s*(?::\s*(.*))?$", line)
        if m:
            out.append((m.group(1), m.group(2) or ""))
    return out


# How uak finds editor tools: bridge names first, then native toolsets (tool search via list_toolsets, the describe
# tool and call_tool, or eager "Toolset.Tool" names). UE 5.8 describes one toolset with describe_toolset; UE 5.9 has
# describe_toolsets and describe_tools instead (Epic's 5.9 page names the tools, not their arguments, so those are
# read from each tool's own input schema).
TOOL_KINDS = {
    "python": {
        "direct": ("ue_run_python", "run_python", "execute_python"),
        "regex": r"^(ue_)?(run|exec|execute)_?python(_?(code|script|command))?$",
        "toolset_hint": r"python|script|agentkit|bridge",
        "arg_names": ("code", "script", "python", "source", "command"),
    },
    "console": {
        "direct": ("ue_console", "console", "execute_console_command", "exec_console_command"),
        "regex": r"^(ue_)?((run|exec|execute)_?)?console(_?command)?$",
        "toolset_hint": r"console|command|agentkit|bridge",
        "arg_names": ("command", "cmd", "console_command"),
    },
    "live_coding": {
        "direct": ("ue_live_coding_compile",),
        "regex": r"^(ue_)?(live_?coding_?compile|compile_?live_?coding)$",
        "toolset_hint": r"live ?coding",
        "arg_names": (),
    },
    "save_assets": {
        "direct": ("save_assets",),
        "regex": r"^save_?assets?$",
        "toolset_hint": r"asset",
        "arg_names": ("asset_paths", "paths", "assets", "asset_path", "path"),
    },
}

# What to do instead when the native link (Epic's MCP, UE 5.8 and newer) offers no tool for editor Python or console
# commands. Only what is confirmed: Epic documents `execute_python` (toolset PythonScriptingTools, plugin
# EditorToolset) for UE 5.9; for UE 5.8 its texts name only ProgrammaticToolset.execute_tool_script, a script tool
# that calls the other tools, and they disagree on what else that script may do.
SWITCH_TO_BRIDGE = ("ask the human to switch the editor link to the AgentKitBridge plugin by re-running AgentKit "
                    "setup (AgentKit/agentkit.cmd, or AgentKit/agentkit) and choosing the bridge")
NO_NATIVE_TOOL_HINT = {
    "python": ("This editor's MCP server offered uak no tool that runs editor Python. UE 5.9 has one "
               "(`execute_python` in the PythonScriptingTools toolset; it needs the EditorToolset plugin and the "
               "Python Editor Script Plugin). On UE 5.8 Epic names only ProgrammaticToolset.execute_tool_script, a "
               "script that calls other tools; whether it can do more is not confirmed, so do not count on "
               "`import unreal` there. Do asset, actor and Blueprint work with the toolsets instead (list_toolsets, "
               "then the describe tool, then call_tool). For work that needs editor Python, close the editor with "
               "`uak editor close` (it refuses if anything is unsaved; if so, ask the human to save and close it), "
               "then run `uak py FILE --headless`; or " + SWITCH_TO_BRIDGE + "."),
    "console": ("This editor's MCP server offered uak no console-command tool. UE 5.9 lists a Console toolset; on "
                "UE 5.8 this kit found only EditorAppToolset's SearchCVars, which reads CVar values, and "
                "LogsToolset's SetVerbosity. Ask the human to type the command in the editor's console, or "
                + SWITCH_TO_BRIDGE + "."),
    "live_coding": ("Enable the LiveCodingToolset plugin (UE 5.8 and newer) or the AgentKitBridge plugin, "
                    "or press Ctrl+Alt+F11 in the editor."),
}


def mcp_settings_place(engine_version):
    """Where the editor's Model Context Protocol settings are, for the engine version text `engine_version` ("5.9.0";
    "" when it is not known): Epic moved them in UE 5.9."""
    try:
        version = tuple(int(x) for x in str(engine_version or "").split(".")[:2])
    except ValueError:
        version = ()
    if len(version) == 2 and version >= (5, 9):
        return "Editor Preferences > Agentic Workflows > Model Context Protocol"
    if len(version) == 2:
        return "Editor Preferences > General > Model Context Protocol"
    return "Editor Preferences > Model Context Protocol (under General on UE 5.8, under Agentic Workflows on UE 5.9)"


def project_engine_version(project):
    """The engine version setup recorded for this computer (AgentKit/.local/machine.json), or ""."""
    return str((getattr(project, "machine", None) or {}).get("engine_version") or "")


def mcp_unreachable_hint(project):
    """What to do when the editor MCP server does not answer."""
    if project.editor_link != "native":
        return "Is the editor running? Start it with `uak editor`."
    return ("Is the editor running? Start it with `uak editor` (it passes -ModelContextProtocolStartServer). If the "
            "editor is already open, its MCP server is not running on port %d (on UE 5.8 it starts only when asked "
            "to; on UE 5.9 it starts with the editor unless Auto Start Server was turned off, on its own port "
            "setting): ask the human to check %s (Auto Start Server on, Server Port Number %d) and restart the "
            "editor, or to run `ModelContextProtocol.StartServer %d` in the editor's console."
            % (project.editor_port, mcp_settings_place(project_engine_version(project)), project.editor_port,
               project.editor_port))


def resolve_editor_tool(client, kind):
    """Find the tool for kind; returns a spec dict or None."""
    spec = TOOL_KINDS[kind]
    rx = re.compile(spec["regex"], re.I)
    tools = client.list_tools()
    by_name = dict((t.get("name"), t) for t in tools if t.get("name"))
    for name in spec["direct"]:
        if name in by_name:
            return {"via": "direct", "tool": name, "schema": by_name[name].get("inputSchema") or {}}
    for name in sorted(by_name):
        short = name.rsplit(".", 1)[-1]
        if "." in name and rx.match(short):
            return {"via": "direct", "tool": name, "schema": by_name[name].get("inputSchema") or {}}
    if "call_tool" in by_name and "list_toolsets" in by_name:
        catalog = tool_result_text(client.call_tool("list_toolsets", {}))
        hint = re.compile(spec["toolset_hint"], re.I)
        for ts_name, desc in parse_toolset_catalog(catalog):
            if not hint.search(ts_name + " " + desc):
                continue
            for tool in describe_native_toolset(client, by_name, ts_name):
                full = str(tool.get("name") or "")
                short = full.rsplit(".", 1)[-1]
                if rx.match(short):
                    return {"via": "call_tool", "toolset": ts_name, "tool": short,
                            "schema": tool.get("inputSchema") or tool.get("input_schema") or {},
                            "call_schema": by_name["call_tool"].get("inputSchema") or {}}
    return None


def _schema_props(tool):
    props = ((tool or {}).get("inputSchema") or {}).get("properties")
    return props if isinstance(props, dict) else {}


def describe_native_toolset(client, by_name, ts_name):
    """The tools of one toolset of Epic's MCP server, as a list of dicts with `name` and an input schema. UE 5.8:
    describe_toolset (toolset_name). UE 5.9: describe_toolsets, whose argument names Epic's page does not give (only
    include_schemas), so they are read from the tool's own input schema: the list (or text) argument takes the
    toolset's name, a schema switch is turned on. [] when the server has neither tool or the answer is not understood
    (the caller then reports that it found no tool)."""
    if "describe_toolset" in by_name:
        res = client.call_tool("describe_toolset", {"toolset_name": ts_name})
    elif "describe_toolsets" in by_name:
        args, named = {}, False
        for key, prop in _schema_props(by_name["describe_toolsets"]).items():
            kind = prop.get("type") if isinstance(prop, dict) else None
            if "schema" in key.lower():
                args[key] = True
            elif not named and kind == "array":
                args[key], named = [ts_name], True
            elif not named and kind == "string" and re.search(r"toolset|name", key, re.I):
                args[key], named = ts_name, True
        if not named:
            args["toolset_names"] = [ts_name]
        args.setdefault("include_schemas", True)
        res = client.call_tool("describe_toolsets", args)
    else:
        return []
    if res.get("isError"):
        return []
    try:
        data = json.loads(tool_result_text(res))
    except ValueError:
        return []
    found = []

    def walk(node, depth=0):
        if depth > 6:
            return
        if isinstance(node, dict):
            tools = node.get("tools")
            if isinstance(tools, list):
                found.extend(t for t in tools if isinstance(t, dict) and t.get("name"))
            for value in node.values():
                if isinstance(value, (dict, list)) and value is not tools:
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)
    walk(data)
    return found


def native_call_args(spec, args):
    """The arguments of Epic's call_tool for the tool in `spec`. UE 5.8 names them toolset_name, tool_name and
    arguments; another engine's names are read from call_tool's own input schema when it has others."""
    names = {"toolset": "toolset_name", "tool": "tool_name", "arguments": "arguments"}
    props = (spec.get("call_schema") or {}).get("properties")
    props = props if isinstance(props, dict) else {}
    if props and not all(v in props for v in names.values()):
        for key in props:
            low = key.lower()
            if "toolset" in low:
                names["toolset"] = key
            elif "arg" in low or "param" in low or "input" in low:
                names["arguments"] = key
            elif "tool" in low or low == "name":
                names["tool"] = key
    return {names["toolset"]: spec["toolset"], names["tool"]: spec["tool"], names["arguments"]: args}


def editor_tool_args(spec, kind, value):
    names = TOOL_KINDS[kind]["arg_names"]
    if not names:
        return {}
    props = (spec.get("schema") or {}).get("properties") or {}
    lower = dict((k.lower(), k) for k in props)
    key = None
    for n in names:
        if n in lower:
            key = lower[n]
            break
    if key is None:
        key = list(props)[0] if len(props) == 1 else names[0]
    prop_type = (props.get(key) or {}).get("type") if isinstance(props.get(key), dict) else None
    val = value
    if kind == "save_assets":
        if isinstance(value, (list, tuple)):
            val = value[0] if (prop_type == "string" and len(value) == 1) else list(value)
        elif prop_type == "array":
            val = [value]
    args = {key: val}
    if kind == "python" and ("mode" in lower or spec["tool"] == "ue_run_python"):
        args[lower.get("mode", "mode")] = "exec"
    return args


def invoke_editor_tool(client, spec, args, timeout=None):
    if spec["via"] == "direct":
        announce_mcp(client.url, "tools/call", spec["tool"])
        return client.call_tool(spec["tool"], args, timeout=timeout)
    announce_mcp(client.url, "tools/call", "call_tool %s.%s" % (spec["toolset"], spec["tool"]))
    return client.call_tool("call_tool", native_call_args(spec, args), timeout=timeout)


def describe_spec(spec):
    if spec["via"] == "direct":
        return spec["tool"]
    return "call_tool(toolset_name=%s, tool_name=%s)" % (spec["toolset"], spec["tool"])


def live_coding_outcome(result):
    """(ok or None if unknown/asynchronous, text) for a Live Coding tool result."""
    text = unwrap_return_value(tool_result_text(result))
    if result.get("isError") or text.strip().startswith("Error"):
        return False, text
    m = re.search(r"Result:\s*(\w+)", text)
    if m:
        return m.group(1) in ("Success", "NoChanges"), text
    try:
        obj = json.loads(text)
    except ValueError:
        obj = None
    if isinstance(obj, dict) and obj.get("requested") and "result" not in obj:
        return None, text  # asynchronous (bridge): poll the log
    if re.search(r"Live coding (failed|canceled)|\bFailure\b", text):
        return False, text
    if re.search(r"Live coding succeeded|\bSuccess\b|NoChanges", text):
        return True, text
    return None, text


_LC_START = "Starting Live Coding compile"


def live_coding_marker(client):
    """(text of the last compile-start line, number of them) in the editor log tail, before triggering."""
    try:
        lines = tool_result_text(client.call_tool("ue_log_tail", {"lines": 400})).splitlines()
    except McpError:
        return None, 0
    starts = [l for l in lines if _LC_START in l]
    return (starts[-1] if starts else None), len(starts)


def wait_live_coding_log(client, timeout, marker=(None, 0), poll=2.0):
    """Poll ue_log_tail until LogLiveCoding reports a result after a compile start newer than marker."""
    prev_line, prev_count = marker
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(poll)
        try:
            res = client.call_tool("ue_log_tail", {"lines": 400})
        except McpError:
            continue
        lines = tool_result_text(res).splitlines()
        starts = [i for i, line in enumerate(lines) if _LC_START in line]
        if not starts:
            continue
        start = starts[-1]
        if lines[start] == prev_line and len(starts) <= prev_count:
            continue  # our compile has not been logged yet
        for line in lines[start + 1:]:
            if "LogLiveCoding" not in line:
                continue
            if "Live coding succeeded" in line:
                return True, line
            if "Live coding failed" in line or "Live coding canceled" in line:
                return False, line
    return None, "timed out waiting for LogLiveCoding results"


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------

def jobs_dir(project):
    return os.path.join(project.local_dir, "jobs")


def start_job(project, kind, cmds, cwd):
    """Run cmds sequentially in a detached runner; output goes to jobs/<id>.log, status to <id>.json."""
    jid = "%s-%s-%s" % (kind, timestamp(), uuid.uuid4().hex[:4])
    d = jobs_dir(project)
    log = os.path.join(d, jid + ".log")
    status = os.path.join(d, jid + ".json")
    for c in cmds:
        announce(c)
    OUT.info("   background job %s" % jid)
    OUT.info("   log:    %s" % log)
    OUT.info("   status: %s   (uak jobs %s)" % (status, jid))
    if OUT.dry_run:
        return jid
    ensure_dir(d)
    info = {"id": jid, "kind": kind, "cmds": [[str(x) for x in c] for c in cmds], "cwd": cwd, "log": log,
            "status": "starting", "exit_code": None, "started": iso_now(), "finished": None,
            "runner_pid": None, "pid": None}
    write_json_atomic(status, info)
    runner = [sys.executable, "-X", "utf8", entry_script(), "_job", status]
    spawn_detached(runner, cwd=cwd, hidden_console=True, quiet=True)
    _prune_local_jobs(project)
    return jid


def job_runner(status_path):
    """Hidden entry point: uak.py _job <status.json>."""
    try:
        info = read_json(status_path)
    except (OSError, IOError, ValueError) as e:
        sys.stderr.write("uak _job: cannot read %s: %s\n" % (status_path, e))
        return EXIT_USAGE
    info["runner_pid"] = os.getpid()
    info["status"] = "running"
    write_json_atomic(status_path, info)
    rc = 0
    with open(info["log"], "ab") as logf:
        for cmd in info.get("cmds") or []:
            logf.write(("uak job %s: %s\n" % (info["id"], quote_cmd(cmd))).encode("utf-8"))
            logf.flush()
            try:
                proc = _popen(cmd, cwd=info.get("cwd"), stdout=logf, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL)
            except OSError as e:
                logf.write(("uak job: could not start: %s\n" % e).encode("utf-8"))
                rc = EXIT_ENV
                break
            info["pid"] = proc.pid
            write_json_atomic(status_path, info)
            rc = proc.wait()
            if rc != 0:
                break
        logf.write(("uak job %s finished with exit code %s\n" % (info["id"], rc)).encode("utf-8"))
    info["status"] = "succeeded" if rc == 0 else "failed"
    info["exit_code"] = rc
    info["finished"] = iso_now()
    write_json_atomic(status_path, info)
    return exit_code_of(rc)


def load_jobs(project):
    jobs = []
    for path in glob_in(jobs_dir(project), "*.json"):
        info = load_json_or(path, None)
        if not isinstance(info, dict) or "id" not in info:
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        info["_mtime"] = mtime
        st = info.get("status")
        if st in ("starting", "running", "orphaned"):
            rpid = info.get("runner_pid")
            cpid = info.get("pid")
            runner_up = pid_alive(rpid)
            child_up = pid_alive(cpid)
            if not runner_up and child_up:
                info["status"] = "orphaned"
            elif not runner_up and not child_up:
                need_grace = (st == "starting" and not rpid)
                if not need_grace or (time.time() - mtime > 30):
                    # Re-read before marking lost: job_runner writes final status atomically before exiting.
                    fresh = load_json_or(path, None)
                    if isinstance(fresh, dict) and fresh.get("status") not in ("starting", "running", "orphaned"):
                        fresh["_mtime"] = mtime
                        info = fresh
                    else:
                        if isinstance(fresh, dict) and "id" in fresh:
                            fresh["_mtime"] = mtime
                            info = fresh
                        info["status"] = "lost"
                        if not info.get("finished"):
                            info["finished"] = iso_now()
                        if not OUT.dry_run:
                            try:
                                clean = dict((k, v) for k, v in info.items() if not str(k).startswith("_"))
                                write_json_atomic(path, clean)
                            except (OSError, IOError):
                                pass
        jobs.append(info)
    jobs.sort(key=lambda j: j["_mtime"])
    return jobs


# ---------------------------------------------------------------------------
# automation report
# ---------------------------------------------------------------------------

_STATE_BY_INDEX = ("notrun", "inprocess", "fail", "success", "skipped")
_EVENT_BY_INDEX = ("info", "warning", "error")


def _norm_state(value):
    if isinstance(value, int) and 0 <= value < len(_STATE_BY_INDEX):
        return _STATE_BY_INDEX[value]
    return re.sub(r"[^a-z]", "", str(value or "").lower()) or "notrun"


def parse_automation_report(path):
    """Summarize <ReportExportPath>/index.json (FAutomatedTestPassResults, camelCase JSON)."""
    data = read_json(path)
    tests = []
    for t in data.get("tests") or []:
        if not isinstance(t, dict):
            continue
        errors, warnings = [], []
        for entry in t.get("entries") or []:
            event = (entry or {}).get("event") or {}
            etype = event.get("type")
            if isinstance(etype, int):
                etype = _EVENT_BY_INDEX[etype] if 0 <= etype < len(_EVENT_BY_INDEX) else "info"
            etype = str(etype or "").lower()
            msg = str(event.get("message") or "")
            fname = entry.get("filename")
            if fname:
                msg += " [%s:%s]" % (fname, entry.get("lineNumber", 0))
            if etype == "error":
                errors.append(msg)
            elif etype == "warning":
                warnings.append(msg)
        tests.append({
            "name": t.get("testDisplayName") or t.get("fullTestPath") or "?",
            "path": t.get("fullTestPath") or "",
            "state": _norm_state(t.get("state")),
            "duration": t.get("duration", 0),
            "errors": errors,
            "warnings": warnings,
        })
    failures = [t for t in tests if t["state"] == "fail"]
    summary = {
        "succeeded": int(data.get("succeeded", len([t for t in tests if t["state"] == "success"])) or 0),
        "succeeded_with_warnings": int(data.get("succeededWithWarnings", 0) or 0),
        "failed": int(data.get("failed", len(failures)) or 0),
        "not_run": int(data.get("notRun", 0) or 0),
        "in_process": int(data.get("inProcess", 0) or 0),
        "skipped": len([t for t in tests if t["state"] == "skipped"]),
        "total_duration": data.get("totalDuration", 0),
        "tests": tests,
        "failures": failures,
    }
    summary["total"] = len(tests)
    summary["failed"] = max(summary["failed"], len(failures))
    return summary


def _test_echo(line):
    return ("Test Completed. Result=" in line or "TEST COMPLETE. EXIT CODE" in line
            or "Automation: RunTests=" in line or "No automation tests matched" in line
            or "Found " in line and "automation tests" in line
            or "LogAutomationController: Error:" in line)


