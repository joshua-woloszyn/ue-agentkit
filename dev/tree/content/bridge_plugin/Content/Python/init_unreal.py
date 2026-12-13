# AgentKitBridge start-up hook.
# The editor runs every init_unreal.py found on sys.path in the console's public
# scope, so everything here stays inside one private function that is deleted again.
# The real work (editor-only guard, lazy start on the first Slate tick) lives in
# the agentkit_bridge package next to this file.


def _agentkit_bridge_boot():
    import sys

    # Keep __pycache__ out of <Project>/Plugins/AgentKitBridge (it would show up in VCS).
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        import agentkit_bridge
        agentkit_bridge.start()
    except Exception:
        import traceback
        import unreal
        unreal.log_error("[AgentKitBridge] failed to initialise:\n" + traceback.format_exc())
    finally:
        sys.dont_write_bytecode = previous


_agentkit_bridge_boot()
del _agentkit_bridge_boot
