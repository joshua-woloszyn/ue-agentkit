"""MCP over Streamable HTTP: JSON-RPC core plus a threaded HTTP server.

Pure Python, standard library only, and no `unreal` import: everything here runs on
HTTP worker threads. Tools that need the editor are marked game_thread=True and are
handed to the game thread through a GameThreadDispatcher.

Transport behaviour (single endpoint, default /mcp):
* POST: one JSON-RPC message or a batch. Requests get an application/json reply;
  notifications and client responses alone get 202 with no body.
* GET: 405 (no server-initiated SSE stream). DELETE: ends the session.
* `initialize` creates a session and returns it in the Mcp-Session-Id header.
  Requests without a session (stateless clients) are accepted too; an unknown
  session id gets 404 so the client re-initialises.
* DNS-rebinding protection: Host must be 127.0.0.1:<port> or localhost:<port>. Otherwise 403.
* Browser protection: MCP clients (uak, agent CLIs) send no Origin header. A request
  that carries one must come from the bridge's own origin (http://127.0.0.1:<port> or
  http://localhost:<port>, which serves no pages), else 403: a page on another local
  port (a dev server, a notebook) is not trusted. The transport spec requires 403 for an
  invalid Origin. POST must also be Content-Type: application/json, else 415 (as the
  official MCP SDKs answer): browsers send that type cross-origin only after a CORS
  preflight, and OPTIONS gets 405, so no-cors fetches and HTML forms never run a tool.
* Optional shared secret: a server created with token="..." requires
  "Authorization: Bearer <token>" on every request (constant-time compare), else 401.
  Without it any local process can call the endpoint (same as UE 5.8's native MCP).
"""

import collections
import errno
import functools
import hmac
import json
import os
import re
import socket
import socketserver
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .dispatch import DispatcherStopped, DispatchTimeout

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28")
LATEST_PROTOCOL_VERSION = PROTOCOL_VERSIONS[-1]

SESSION_HEADER = "Mcp-Session-Id"
PROTOCOL_HEADER = "MCP-Protocol-Version"
MAX_BODY_BYTES = 16 * 1024 * 1024
LOCAL_HOSTS = ("127.0.0.1", "localhost")
JSON_MEDIA_TYPE = "application/json"
HEX_DIGITS = b"0123456789abcdefABCDEF"
# After a rejected request: how long / how much of the unread body to drain before closing.
LINGER_SECONDS = 0.5
LINGER_BYTES = 1024 * 1024

# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
TRANSPORT_ERROR = -32000
SESSION_NOT_FOUND = -32001


class ToolError(Exception):
    """An expected tool failure: the message is returned as isError content, no traceback."""


class Tool(object):
    """One MCP tool.

    handler(args, ctx) returns a str (sent as is) or JSON-serialisable data (sent as
    indented JSON text), or raises ToolError. game_thread=False tools must not touch
    `unreal`: they run on the HTTP thread.
    """

    def __init__(self, name, description, input_schema, handler, game_thread=True,
                 timeout=None, title=None, annotations=None, after_dispatch=None):
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.handler = handler
        self.game_thread = game_thread
        self.timeout = timeout
        self.title = title
        self.annotations = annotations
        self.after_dispatch = after_dispatch

    def describe(self):
        info = collections.OrderedDict()
        info["name"] = self.name
        if self.title:
            info["title"] = self.title
        info["description"] = self.description
        info["inputSchema"] = self.input_schema
        if self.annotations:
            info["annotations"] = self.annotations
        return info


class CallContext(object):
    """Per-call information handed to tool handlers."""

    def __init__(self, session_id, tool_name):
        self.session_id = session_id or ""
        self.tool_name = tool_name


class _RpcError(Exception):
    def __init__(self, code, message, data=None):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.data = data


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def error_body(req_id, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def tool_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


def to_text(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, ensure_ascii=False, default=str)


def run_tool(tool, args, ctx):
    """Run a tool handler and turn the outcome into (is_error, text). Never raises."""
    try:
        result = tool.handler(args, ctx)
        return False, to_text(result)
    except ToolError as exc:
        return True, str(exc) or tool.name + " failed"
    except BaseException:  # SystemExit from user code must not escape either
        return True, "%s failed:\n%s" % (tool.name, traceback.format_exc())


def _coerce(name, spec, value):
    kind = spec.get("type")
    if kind == "string":
        if not isinstance(value, str):
            return None, "'%s' must be a string" % name
        enum = spec.get("enum")
        if enum and value not in enum:
            return None, "'%s' must be one of %s" % (name, ", ".join(enum))
        return value, None
    if kind == "integer":
        if isinstance(value, bool):
            return None, "'%s' must be an integer" % name
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        elif isinstance(value, str) and re.match(r"^-?[0-9]+$", value.strip()):
            value = int(value.strip())
        if not isinstance(value, int):
            return None, "'%s' must be an integer" % name
        low, high = spec.get("minimum"), spec.get("maximum")
        if (low is not None and value < low) or (high is not None and value > high):
            return None, "'%s' must be between %s and %s" % (name, low, high)
        return value, None
    if kind == "boolean":
        if isinstance(value, bool):
            return value, None
        if isinstance(value, int) and value in (0, 1):
            return bool(value), None
        if isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0"):
            return value.strip().lower() in ("true", "1"), None
        return None, "'%s' must be a boolean" % name
    return value, None


def validate_arguments(schema, args):
    """Light JSON-schema check: required, type, enum, min/max, defaults.

    Returns (arguments_with_defaults, [error, ...]). Unknown keys are kept and ignored.
    """
    props = schema.get("properties") or {}
    out = dict(args)
    errors = []
    for name, spec in props.items():
        if out.get(name) is None:
            if "default" in spec:
                out[name] = spec["default"]
            continue
        value, err = _coerce(name, spec, out[name])
        if err:
            errors.append(err)
        else:
            out[name] = value
    for name in schema.get("required") or ():
        if out.get(name) is None:
            errors.append("'%s' is required" % name)
    return out, errors


def origin_allowed(origin, port):
    """No Origin (non-browser client) is fine; otherwise only the bridge's own origin.

    Loopback origins on other ports are rejected on purpose: they are other local web
    servers (dev servers, notebooks, local web apps) whose pages may run untrusted script,
    and no real client needs them, since the bridge answers no CORS preflight anyway.
    """
    if origin is None:
        return True
    try:
        parts = urlsplit(origin.strip())
        host = (parts.hostname or "").lower()
        origin_port = parts.port
    except ValueError:
        return False
    if parts.scheme != "http" or parts.path or parts.query or parts.fragment or parts.username:
        return False
    return host in LOCAL_HOSTS and (origin_port or 80) == port


def host_allowed(host_header, port):
    if not host_header:
        return False
    host = host_header.strip().lower()
    return host in ["%s:%d" % (name, port) for name in LOCAL_HOSTS]


def content_type_allowed(content_type):
    """True for application/json, case-insensitive, with or without parameters (charset)."""
    if not content_type:
        return False
    return content_type.split(";", 1)[0].strip().lower() == JSON_MEDIA_TYPE


def token_allowed(auth_header, token):
    """True when no token is required, or the Authorization header is "Bearer <token>"."""
    if not token:
        return True
    if not auth_header:
        return False
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    # Compare bytes: compare_digest refuses non-ASCII str. http.server decodes header values
    # as latin-1, so encoding back to latin-1 gives the bytes the client sent; a non-ASCII
    # token then matches whether the client sent it as UTF-8 or as latin-1.
    sent = parts[1].strip()
    try:
        sent_bytes = sent.encode("latin-1")
    except UnicodeEncodeError:
        sent_bytes = sent.encode("utf-8")
    wanted = [token.encode("utf-8")]
    try:
        if token.encode("latin-1") != wanted[0]:
            wanted.append(token.encode("latin-1"))
    except UnicodeEncodeError:
        pass
    ok = False
    for candidate in wanted:
        ok = hmac.compare_digest(sent_bytes, candidate) or ok
    return ok


def describe_bind_error(exc, host, port):
    """A clear, actionable message for a failed bind."""
    code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    if code in (errno.EADDRINUSE, 10048, 98, 48):
        reason = "is already in use (another editor or program is listening on it)"
    elif code in (errno.EACCES, 10013):
        reason = ("is in use or reserved by Windows (check: netsh interface ipv4 show "
                  "excludedportrange protocol=tcp)")
    else:
        reason = "could not be opened (%s)" % exc
    # 7.1: names the way that lasts. A port typed into AgentKit/project.json by hand was undone by the next setup
    # run, and the agents' own files kept the old port.
    return ("Port %d on %s %s. The MCP bridge is NOT running. To give it another port: close "
            "the editor, re-run AgentKit setup with --editor-port N (N is a free port, for "
            "example %d; setup writes it for the bridge and for every agent), then open the "
            "editor again." % (port, host, reason, port + 1 if port < 65535 else port - 1))


# ---------------------------------------------------------------------------
# JSON-RPC / MCP core
# ---------------------------------------------------------------------------
class McpApp(object):
    """Transport-independent MCP server state: tools, sessions, method dispatch."""

    def __init__(self, tools, dispatcher=None, server_name="agentkit-bridge",
                 server_version="0", title=None, instructions="", default_timeout=60.0,
                 log=None, on_session_closed=None, max_sessions=64):
        self.tools = collections.OrderedDict((tool.name, tool) for tool in tools)
        self.dispatcher = dispatcher
        self.server_name = server_name
        self.server_version = server_version
        self.title = title
        self.instructions = instructions
        self.default_timeout = default_timeout
        self._log = log
        self._on_session_closed = on_session_closed
        self._max_sessions = max_sessions
        self._sessions = collections.OrderedDict()
        self._lock = threading.Lock()

    # ---- logging (thread-safe by contract of the injected callable) -------
    def log(self, level, message):
        if self._log is not None:
            try:
                self._log(level, message)
            except Exception:
                pass

    # ---- sessions ----------------------------------------------------------
    def _new_session(self, protocol_version, client_info):
        sid = uuid.uuid4().hex
        evicted = []
        with self._lock:
            self._sessions[sid] = {"protocol": protocol_version, "client": client_info}
            while len(self._sessions) > self._max_sessions:
                evicted.append(self._sessions.popitem(last=False)[0])
        for old in evicted:
            self._session_closed(old)
        return sid

    def has_session(self, sid):
        with self._lock:
            if sid in self._sessions:
                self._sessions.move_to_end(sid)
                return True
        return False

    def session_count(self):
        with self._lock:
            return len(self._sessions)

    def close_session(self, sid):
        with self._lock:
            found = self._sessions.pop(sid, None) is not None
        if found:
            self._session_closed(sid)
        return found

    def _session_closed(self, sid):
        if self._on_session_closed is not None:
            try:
                self._on_session_closed(sid)
            except Exception:
                self.log("warning", "session cleanup failed:\n" + traceback.format_exc())

    # ---- messages -----------------------------------------------------------
    def handle_payload(self, payload, session_id):
        """Process a parsed POST body. Returns (response or None, extra headers)."""
        headers = {}
        if isinstance(payload, list):
            if not payload:
                return error_body(None, INVALID_REQUEST, "Invalid Request: empty batch"), headers
            responses = []
            for message in payload:
                response = self._handle_message(message, session_id, headers)
                if response is not None:
                    responses.append(response)
            return (responses or None), headers
        return self._handle_message(payload, session_id, headers), headers

    def _handle_message(self, message, session_id, headers):
        if not isinstance(message, dict):
            return error_body(None, INVALID_REQUEST, "Invalid Request: expected a JSON object")
        method = message.get("method")
        if method is None:
            if "result" in message or "error" in message:
                return None  # a client response; we never send server requests
            return error_body(message.get("id"), INVALID_REQUEST, "Invalid Request: missing 'method'")
        if not isinstance(method, str):
            return error_body(message.get("id"), INVALID_REQUEST, "Invalid Request: 'method' must be a string")
        if "id" not in message:
            return None  # notification: initialized, cancelled, progress, ... nothing to do
        req_id = message.get("id")
        if isinstance(req_id, bool) or not isinstance(req_id, (str, int, float)):
            return error_body(None, INVALID_REQUEST, "Invalid Request: 'id' must be a string or number")
        try:
            result = self._dispatch(method, message.get("params"), session_id, headers)
        except _RpcError as exc:
            return error_body(req_id, exc.code, exc.message, exc.data)
        except Exception:
            self.log("error", "internal error in %s:\n%s" % (method, traceback.format_exc()))
            return error_body(req_id, INTERNAL_ERROR, "Internal error while handling %s" % method)
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _dispatch(self, method, params, session_id, headers):
        if method == "initialize":
            return self._initialize(params, headers)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [tool.describe() for tool in self.tools.values()]}
        if method == "tools/call":
            return self._call_tool(params, session_id)
        raise _RpcError(METHOD_NOT_FOUND, "Method not found: %s" % method)

    def _initialize(self, params, headers):
        params = params if isinstance(params, dict) else {}
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
        client = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        sid = self._new_session(version, client)
        headers[SESSION_HEADER] = sid
        self.log("info", "MCP client connected: %s %s (protocol %s)" % (
            client.get("name") or "unknown", client.get("version") or "", version))
        info = collections.OrderedDict([("name", self.server_name), ("version", self.server_version)])
        if self.title:
            info["title"] = self.title
        result = collections.OrderedDict()
        result["protocolVersion"] = version
        result["capabilities"] = {"tools": {"listChanged": False}}
        result["serverInfo"] = info
        if self.instructions:
            result["instructions"] = self.instructions
        return result

    def _call_tool(self, params, session_id):
        if not isinstance(params, dict):
            raise _RpcError(INVALID_PARAMS, "tools/call params must be an object")
        name = params.get("name")
        tool = self.tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise _RpcError(INVALID_PARAMS, "Unknown tool: %s" % (name,))
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return tool_result("%s: 'arguments' must be an object" % name, True)
        args, problems = validate_arguments(tool.input_schema, args)
        if problems:
            return tool_result("Invalid arguments for %s: %s" % (name, "; ".join(problems)), True)
        runner = functools.partial(run_tool, tool, args, CallContext(session_id, name))
        if not tool.game_thread or self.dispatcher is None:
            is_error, text = runner()
        else:
            timeout = tool.timeout or self.default_timeout
            try:
                is_error, text = self.dispatcher.call(runner, timeout)
            except DispatchTimeout as exc:
                return tool_result("%s timed out: %s" % (name, exc), True)
            except DispatcherStopped as exc:
                return tool_result("%s: %s" % (name, exc), True)
            except Exception as exc:
                return tool_result("%s failed on the game thread: %s" % (name, exc), True)
        if not is_error and tool.after_dispatch is not None:
            try:
                is_error, text = tool.after_dispatch(args, is_error, text)
            except Exception as exc:
                return tool_result("%s post-step failed: %s" % (name, exc), True)
        return tool_result(text, is_error)


def _contains_initialize(payload):
    messages = payload if isinstance(payload, list) else [payload]
    return any(isinstance(m, dict) and m.get("method") == "initialize" for m in messages)


class _BodyError(Exception):
    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


def _read_chunked(rfile, limit):
    chunks = []
    total = 0
    while True:
        line = rfile.readline(65537)
        if not line:
            raise _BodyError(400, "truncated chunked body")
        digits = line.split(b";", 1)[0].strip()
        # Hex digits only: int(x, 16) alone would also take "-1" (read to EOF), "0x10", "1_0".
        if not digits or any(ch not in HEX_DIGITS for ch in bytearray(digits)):
            raise _BodyError(400, "bad chunk size")
        size = int(digits, 16)
        if size == 0:
            while True:  # skip trailers
                trailer = rfile.readline(65537)
                if trailer in (b"\r\n", b"\n", b""):
                    break
            return b"".join(chunks)
        total += size
        if total > limit:
            raise _BodyError(413, "request body too large")
        chunk = rfile.read(size)
        if len(chunk) != size:
            raise _BodyError(400, "truncated chunked body")
        chunks.append(chunk)
        rfile.readline()  # CRLF after each chunk


# ---------------------------------------------------------------------------
# HTTP transport
# ---------------------------------------------------------------------------
class McpRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AgentKitBridge"
    sys_version = ""
    timeout = 120  # idle keep-alive connections are closed after this many seconds

    # BaseHTTPRequestHandler logs to sys.stderr, which the editor redirects into its
    # own log: never touch it from an HTTP thread.
    def log_message(self, format, *args):
        pass

    # ---- plumbing ------------------------------------------------------------
    def _send(self, status, body=None, headers=None, close=False):
        data = b""
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _reject(self, status, message, code=TRANSPORT_ERROR, headers=None):
        # The request body may be unread: close the connection rather than desync it.
        self._send(status, error_body(None, code, message), headers=headers, close=True)
        self._lingering_close()

    def _lingering_close(self):
        """Stop sending, then discard what the client is still sending (bounded). Closing a socket
        with unread data resets the connection, and the client may lose our reply before reading it."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + LINGER_SECONDS
            left = LINGER_BYTES
            while left > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break  # a slow sender cannot hold the thread past the deadline
                self.connection.settimeout(remaining)
                data = self.connection.recv(min(65536, left))
                if not data:
                    break
                left -= len(data)
        except (OSError, ValueError):
            pass

    def _preflight(self):
        app = self.server.app
        if not host_allowed(self.headers.get("Host"), self.server.port):
            app.log("warning", "rejected request with Host %r" % self.headers.get("Host"))
            self._reject(403, "Forbidden: Host header must be 127.0.0.1:%d or localhost:%d"
                         % (self.server.port, self.server.port))
            return False
        origin = self.headers.get("Origin")
        if not origin_allowed(origin, self.server.port):
            app.log("warning", "rejected request with Origin %r" % origin)
            self._reject(403, "Forbidden: Origin %s is not allowed (MCP clients send no Origin; "
                              "browser pages cannot call this bridge)" % origin)
            return False
        if not token_allowed(self.headers.get("Authorization"), self.server.token):
            app.log("warning", "rejected request without the right bearer token")
            self._reject(401, "Unauthorized: this bridge requires 'Authorization: Bearer <token>' "
                              "(the editor's UAK_BRIDGE_TOKEN)",
                         headers={"WWW-Authenticate": 'Bearer realm="AgentKitBridge"'})
            return False
        path = urlsplit(self.path).path.rstrip("/") or "/"
        if path != self.server.mcp_path:
            self._reject(404, "Not found: the MCP endpoint is %s" % self.server.mcp_path)
            return False
        return True

    def _read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            return _read_chunked(self.rfile, MAX_BODY_BYTES)
        length = self.headers.get("Content-Length")
        if length is None:
            raise _BodyError(411, "Content-Length required")
        try:
            size = int(length)
        except ValueError:
            raise _BodyError(400, "bad Content-Length")
        if size < 0:
            raise _BodyError(400, "bad Content-Length")
        if size > MAX_BODY_BYTES:
            raise _BodyError(413, "request body too large")
        return self.rfile.read(size)

    # ---- verbs ---------------------------------------------------------------
    def do_POST(self):
        if not self._preflight():
            return
        app = self.server.app
        content_type = self.headers.get("Content-Type")
        if not content_type_allowed(content_type):
            # text/plain, form and multipart bodies are what a browser can send without a
            # CORS preflight: never parse them as JSON-RPC.
            app.log("warning", "rejected POST with Content-Type %r" % content_type)
            self._reject(415, "Unsupported Media Type: Content-Type must be application/json")
            return
        version = self.headers.get(PROTOCOL_HEADER)
        if version and version.strip() not in PROTOCOL_VERSIONS:
            self._reject(400, "Unsupported %s: %s (supported: %s)"
                         % (PROTOCOL_HEADER, version, ", ".join(PROTOCOL_VERSIONS)))
            return
        try:
            raw = self._read_body()
        except _BodyError as exc:
            self._reject(exc.status, exc.message)
            return
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            self._send(400, error_body(None, PARSE_ERROR, "Parse error: %s" % exc))
            return
        session_id = (self.headers.get(SESSION_HEADER) or "").strip() or None
        if session_id and not app.has_session(session_id) and not _contains_initialize(payload):
            self._send(404, error_body(None, SESSION_NOT_FOUND,
                                       "Session not found or expired: re-initialize"))
            return
        response, headers = app.handle_payload(payload, session_id)
        if response is None:
            self._send(202, None, headers)
        else:
            self._send(200, response, headers)

    def do_GET(self):
        if not self._preflight():
            return
        self._send(405, error_body(None, TRANSPORT_ERROR,
                                   "Method not allowed: this server has no SSE stream; POST JSON-RPC to %s"
                                   % self.server.mcp_path),
                   headers={"Allow": "POST, DELETE"})

    def do_DELETE(self):
        if not self._preflight():
            return
        session_id = (self.headers.get(SESSION_HEADER) or "").strip()
        if not session_id:
            self._send(400, error_body(None, TRANSPORT_ERROR, "%s header required" % SESSION_HEADER))
        elif self.server.app.close_session(session_id):
            self._send(200)
        else:
            self._send(404, error_body(None, SESSION_NOT_FOUND, "Session not found"))

    def _method_not_allowed(self):
        self._reject(405, "Method not allowed", headers={"Allow": "POST, DELETE"})

    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_OPTIONS = _method_not_allowed


class McpHttpServer(ThreadingHTTPServer):
    """Threaded HTTP server bound to one local address. Binds in the constructor
    (raises OSError when the port is taken); run serve_forever() on a daemon thread."""

    daemon_threads = True
    # On Windows SO_REUSEADDR would let a second editor silently share the port.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 16

    def __init__(self, app, host="127.0.0.1", port=8123, mcp_path="/mcp", token=""):
        self.app = app
        self.mcp_path = mcp_path
        self.token = token or ""  # "" = no Authorization required
        ThreadingHTTPServer.__init__(self, (host, port), McpRequestHandler)

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Skip HTTPServer.server_bind: its socket.getfqdn() can block for seconds.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port

    @property
    def port(self):
        return self.server_address[1]

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, socket.timeout)):
            return  # client went away; not interesting
        self.app.log("warning", "HTTP error while serving %s:\n%s"
                     % (client_address, traceback.format_exc()))
