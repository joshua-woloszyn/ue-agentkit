"""AgentKitBridge: an MCP server inside the Unreal Editor (UE 4.26 - 5.7).

Coding agents connect to http://127.0.0.1:<editor.port>/mcp (Streamable HTTP), the
same way they reach the native MCP server of UE 5.8+.

Lifecycle:
* init_unreal.py calls start() at editor start-up. start() only registers a Slate
  post-tick callback, and only in the editor (unreal.is_editor()).
* The first tick binds the HTTP server and starts its daemon thread. Commandlets
  have no Slate tick and `-game` is not the editor, so neither ever starts it.
* Opt-in per machine: it only serves where AgentKit setup ran for this project
  (AgentKit/.local/machine.json, gitignored) or UAK_BRIDGE=on; otherwise it logs one
  line and stays idle. UAK_BRIDGE=off and -NoAgentKitBridge always win. With
  UAK_BRIDGE_TOKEN set, every request needs "Authorization: Bearer <token>".
* Every tick then drains the queue of calls waiting for the game thread (~10 ms).
* State lives in sys.modules[_RUNTIME_KEY], so reloading this package never starts
  a second server. Use restart() to apply code changes, stop() to shut it down.

Modules: mcp_server (HTTP + JSON-RPC) and dispatch (thread hand-off) are pure
Python; tools holds everything that calls `unreal`.
"""

import functools
import sys
import threading
import traceback
import types

from .settings import BRIDGE_VERSION, TICK_BUDGET_SECONDS

__version__ = BRIDGE_VERSION
__all__ = ["start", "stop", "restart", "status"]

LOG_PREFIX = "[AgentKitBridge] "
_RUNTIME_KEY = "_agentkit_bridge_runtime"


def _runtime():
    runtime = sys.modules.get(_RUNTIME_KEY)
    if runtime is None:
        runtime = types.ModuleType(_RUNTIME_KEY, "AgentKitBridge state (survives reloads)")
        _reset(runtime)
        sys.modules[_RUNTIME_KEY] = runtime
    return runtime


def _reset(runtime):
    runtime.tick_handle = None
    runtime.pending_start = False
    runtime.dispatcher = None
    runtime.server = None
    runtime.thread = None
    runtime.context = None
    runtime.shutdown_handle = None
    runtime.tick_errors = 0


def _log(level, message):
    """Game thread only."""
    import unreal
    text = LOG_PREFIX + message
    if level == "error":
        unreal.log_error(text)
    elif level == "warning":
        unreal.log_warning(text)
    else:
        unreal.log(text)


def _post_log(dispatcher, level, message):
    """Any thread: queue a log line for the game thread."""
    dispatcher.post(functools.partial(_log, level, message))


def _post_drop_scope(dispatcher, context, session_id):
    """Any thread: forget a session's ue_run_python globals (on the game thread)."""
    dispatcher.post(functools.partial(context.drop_python_scope, session_id))


def _command_line():
    """Game thread. Kept here (not in tools) so start() avoids the heavy imports."""
    import unreal
    library = getattr(unreal, "SystemLibrary", None)
    if library is not None and hasattr(library, "get_command_line"):
        try:
            return library.get_command_line() or ""
        except Exception:
            pass
    return ""


def start():
    """Schedule the bridge to start on the first Slate tick.

    Returns True if it was scheduled; False when it is already scheduled/running or
    must not run in this process. Safe to call any number of times. Cheap: the HTTP
    and tool modules are only imported on the first tick, so commandlets never pay
    for them.
    """
    import unreal
    from . import settings

    runtime = _runtime()
    if runtime.tick_handle is not None or runtime.server is not None:
        return False
    if not (hasattr(unreal, "is_editor") and unreal.is_editor()):
        return False  # -game, -server, cooked builds: stay silent

    switch = settings.env_switch()
    if switch == "off":
        _log("info", "disabled by the %s environment variable" % settings.ENV_SWITCH)
        return False
    cmdline = _command_line()
    if settings.command_line_has(cmdline, "NoAgentKitBridge"):
        _log("info", "disabled by -NoAgentKitBridge")
        return False
    if switch != "force" and settings.command_line_has(cmdline, "unattended"):
        _log("info", "not started in an -unattended editor (set %s=force to override)"
             % settings.ENV_SWITCH)
        return False
    if not hasattr(unreal, "register_slate_post_tick_callback"):
        _log("warning", "unreal.register_slate_post_tick_callback is missing; bridge disabled")
        return False

    from .dispatch import GameThreadDispatcher

    runtime.dispatcher = GameThreadDispatcher()
    runtime.pending_start = True
    runtime.tick_errors = 0
    # In commandlets Slate is not initialised: the handle is inert and never ticks.
    runtime.tick_handle = unreal.register_slate_post_tick_callback(_on_tick)
    return True


def _on_tick(delta_seconds):
    runtime = _runtime()
    try:
        if runtime.pending_start:
            runtime.pending_start = False
            if not _start_server(runtime):
                stop(quiet=True)
                return
        if runtime.dispatcher is not None:
            runtime.dispatcher.pump(TICK_BUDGET_SECONDS)
    except Exception:
        runtime.tick_errors += 1
        if runtime.tick_errors <= 3:
            _log("error", "tick callback failed:\n" + traceback.format_exc())


def _start_server(runtime):
    """First tick, game thread: read settings, bind, start the HTTP thread."""
    from . import mcp_server, settings, tools

    context = tools.BridgeContext(BRIDGE_VERSION, settings.HOST, 0, settings.MCP_PATH,
                                  dispatcher=runtime.dispatcher)
    config = settings.load_project_config(context.project_dir)
    for warning in config["warnings"]:
        _log("warning", warning)
    if config["link"] == "none":
        _log("info", "editor.link is 'none' in %s: MCP bridge not started" % config["path"])
        return False
    # Per-machine opt-in: the plugin is committed, but it only serves on machines that ran
    # AgentKit setup for this project (or that set UAK_BRIDGE=on).
    active, reason = settings.activation(context.project_dir)
    if not active:
        _log("info", "MCP bridge %s" % reason)
        return False
    token = settings.env_token()

    dispatcher = runtime.dispatcher
    app = mcp_server.McpApp(
        tools.build_tools(context),
        dispatcher=dispatcher,
        server_name=settings.SERVER_NAME,
        server_version=BRIDGE_VERSION,
        title="UE AgentKit Bridge",
        instructions=tools.INSTRUCTIONS,
        default_timeout=settings.DEFAULT_TIMEOUT,
        log=functools.partial(_post_log, dispatcher),
        on_session_closed=functools.partial(_post_drop_scope, dispatcher, context),
    )
    try:
        server = mcp_server.McpHttpServer(app, settings.HOST, config["port"], settings.MCP_PATH, token=token)
    except OSError as exc:
        _log("error", mcp_server.describe_bind_error(exc, settings.HOST, config["port"]))
        return False

    context.port = server.port
    thread = threading.Thread(target=_serve, args=(server, dispatcher), name="AgentKitBridge-HTTP")
    thread.daemon = True
    thread.start()
    runtime.server = server
    runtime.thread = thread
    runtime.context = context
    _register_shutdown(runtime)
    _log("info", "MCP server listening on %s (bridge %s, %d tools, project %s; %s; %s)"
         % (context.url, BRIDGE_VERSION, len(app.tools), context.project_name, reason,
            "requires %s bearer token" % settings.ENV_TOKEN if token else
            "no auth: any local process can call it, set %s to require a token" % settings.ENV_TOKEN))
    return True


def _serve(server, dispatcher):
    """HTTP thread: never calls `unreal`."""
    try:
        server.serve_forever(poll_interval=0.5)
    except Exception:
        _post_log(dispatcher, "error", "HTTP server stopped unexpectedly:\n" + traceback.format_exc())


def _register_shutdown(runtime):
    import unreal
    if hasattr(unreal, "register_python_shutdown_callback"):
        try:
            runtime.shutdown_handle = unreal.register_python_shutdown_callback(_on_python_shutdown)
        except Exception:
            runtime.shutdown_handle = None


def _on_python_shutdown():
    _runtime().shutdown_handle = None  # being broadcast: do not unregister it now
    stop(quiet=True)


def stop(quiet=False):
    """Stop the server and the tick callback (game thread). Returns True if it was running."""
    import unreal

    runtime = _runtime()
    was_running = runtime.server is not None
    if runtime.tick_handle is not None and hasattr(unreal, "unregister_slate_post_tick_callback"):
        try:
            unreal.unregister_slate_post_tick_callback(runtime.tick_handle)
        except Exception:
            pass
    if runtime.dispatcher is not None:
        runtime.dispatcher.stop()  # wakes HTTP threads still waiting for the game thread
    server, thread = runtime.server, runtime.thread
    if server is not None:
        try:
            if thread is not None and thread.is_alive():
                server.shutdown()
            server.server_close()
        except Exception:
            pass
    if runtime.shutdown_handle is not None and hasattr(unreal, "unregister_python_shutdown_callback"):
        try:
            unreal.unregister_python_shutdown_callback(runtime.shutdown_handle)
        except Exception:
            pass
    _reset(runtime)
    if was_running and not quiet:
        _log("info", "MCP server stopped")
    return was_running


def restart():
    """stop() then start(); the server comes back on the next Slate tick."""
    stop()
    return start()


def status():
    """Plain dict describing the bridge (safe from any thread)."""
    runtime = _runtime()
    server, context = runtime.server, runtime.context
    return {
        "version": BRIDGE_VERSION,
        "running": server is not None,
        "scheduled": bool(runtime.pending_start),
        "port": server.port if server is not None else None,
        "url": context.url if context is not None else None,
    }
