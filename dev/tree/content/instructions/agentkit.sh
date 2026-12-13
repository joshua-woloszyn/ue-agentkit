#!/bin/sh
# Re-run UE AgentKit setup for this project (change agents, settings, regenerate, doctor, uninstall).
here="$(cd "$(dirname "$0")" && pwd)"
py=""
if [ -f "$here/.local/python.txt" ]; then
  py="$(head -n 1 "$here/.local/python.txt" | tr -d '\r')"
fi
if [ -z "$py" ] || [ ! -f "$py" ]; then py="${UAK_PYTHON:-}"; fi
if [ -z "$py" ]; then py="$(command -v python3 || command -v python || true)"; fi
if [ -z "$py" ]; then
  echo "AgentKit: no Python found. Set UAK_PYTHON to a Python 3.7+ (Unreal ships one in Engine/Binaries/ThirdParty/Python3)." >&2
  exit 1
fi
exec "$py" -X utf8 "$here/setup/ue_agentkit_setup.cmd" "$@"
