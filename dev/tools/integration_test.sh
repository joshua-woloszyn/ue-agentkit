#!/bin/bash
# End-to-end checks of a built bundle against the fixtures. Prints PASS/FAIL/SKIP lines; exit 1 on any FAIL.
# usage: integration_test.sh BUNDLE.cmd   (a built ue_agentkit_setup.cmd; tools/run_tests.sh builds one and runs this)
# Works from the release archive (tools/ with tools/fixtures/) and from a maintainer layout (scripts/ next to
# fixtures/). Optional environment variables:
#   UAK_TEST_WORK       scratch folder (default: as testpaths.py says, normally work-tests/ next to this script's
#                       folder); UAK_IT_DIR: this suite's own scratch folder (default: it/ in UAK_TEST_WORK). A folder
#                       the tests did not make is refused.
#   UAK_OLD_RELEASES    folder holding UE_AgentKit_v5.1/, UE_AgentKit_v5.2/, UE_AgentKit_v5.4/ (each with its
#                       ue_agentkit_setup.cmd) for the upgrade checks; or UAK_OLD_5_1, UAK_OLD_5_2, UAK_OLD_5_4 naming
#                       one setup file each. Not set, or one release missing inside the folder: those checks print
#                       SKIP. Set to a path that does not exist: FAIL.
#   UAK_EXPECT_VERSION  the version every part must carry (default: what the bundle's --version prints)
# A scratch folder that is an empty name or cannot be listed, made or entered stops the script (exit 2) before it
# writes anything; UAK_IT_SCRATCH_ONLY=1 stops it right after the scratch folder is made (for test57).
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -d "$HERE/fixtures" ]; then FIX="$HERE/fixtures"; else FIX="$(cd "$HERE/.." && pwd)/fixtures"; fi
# empty fixture folders that some unzip tools (and git) drop
mkdir -p "$FIX/proj_template/Content" "$FIX/proj_template/Source/MyGame/Private" "$FIX/UE_5.7/Engine/Binaries/Win64"
if [ -z "${1:-}" ] || [ ! -f "$1" ]; then echo "usage: $0 BUNDLE.cmd   (a built ue_agentkit_setup.cmd)"; exit 2; fi
BUNDLE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
fails=0; skips=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; fails=$((fails+1)); }
skip() { echo "SKIP  $1"; skips=$((skips+1)); }
check() { if ( eval "$2" ) >/dev/null 2>&1; then pass "$1"; else fail "$1"; fi; }
# a scratch folder: new, empty, or made by the tests before (it holds the marker); anything else is refused, and
# so is a folder that cannot be listed, made or written (the script stops: it never goes on with a wrong path)
scratch() {
  local listing
  [ -n "$1" ] || { echo "integration_test: the scratch folder is an empty name: set UAK_TEST_WORK or UAK_IT_DIR"; exit 2; }
  if [ -d "$1" ]; then
    listing=$(ls -A "$1") || { echo "integration_test: cannot list $1: set UAK_TEST_WORK or UAK_IT_DIR to a folder you can read"; exit 2; }
    if [ -n "$listing" ] && [ ! -f "$1/.uak-test-work" ]; then
      echo "integration_test: $1 is not empty and was not made by the tests: set UAK_TEST_WORK or UAK_IT_DIR to an empty or new folder"; exit 2
    fi
  fi
  mkdir -p "$1" && echo "Scratch folder of the UE AgentKit tests: safe to delete." > "$1/.uak-test-work" ||
    { echo "integration_test: cannot make the scratch folder $1 (a file of that name, or no permission): set UAK_TEST_WORK or UAK_IT_DIR to an empty or new folder"; exit 2; }
}
# a setting that names a path that does not exist is a mistake (FAIL), not a reason to skip
for v in UAK_OLD_RELEASES $(env | sed -n 's/^\(UAK_OLD_[0-9][0-9]*_[0-9][0-9]*\)=.*/\1/p'); do
  val="${!v:-}"; [ -n "$val" ] || continue
  if { [ "$v" = UAK_OLD_RELEASES ] && [ ! -d "$val" ]; } || { [ "$v" != UAK_OLD_RELEASES ] && [ ! -f "$val" ]; }; then
    echo "FAIL  settings: $v=$val does not exist: fix the path or unset it"; exit 2
  fi
done
# an older release's setup file, or nothing (UAK_OLD_5_2, else UAK_OLD_RELEASES/UE_AgentKit_v5.2/ue_agentkit_setup.cmd)
old_release() {
  local var="UAK_OLD_${1//./_}"; local p="${!var:-}"
  if [ -z "$p" ] && [ -n "${UAK_OLD_RELEASES:-}" ]; then p="$UAK_OLD_RELEASES/UE_AgentKit_v$1/ue_agentkit_setup.cmd"; fi
  if [ -n "$p" ] && [ -f "$p" ]; then echo "$p"; fi
}
# a copy of the fake project: the fixtures hold MyGame.uproject.fixture, so that setup's search for other projects
# never finds it in an unzipped archive; the copy gets the real name
copy_project() {
  mkdir -p "$1" && cp -r "$FIX/proj_template/." "$1/" || return 1
  find "$1" -name '*.uproject.fixture' -exec sh -c 'mv "$1" "${1%.fixture}"' _ {} \;
}
# portable helpers (no GNU-only stat -c, touch -d or md5sum)
mtimes() { python3 -c 'import os,sys;print(" ".join(str(int(os.stat(p).st_mtime)) for p in sys.argv[1:]))' "$@"; }
days_old() { python3 -c 'import os,sys,time;t=time.time()-float(sys.argv[1])*86400;[os.utime(p,(t,t)) for p in sys.argv[2:]]' "$@"; }
# closed_port PROJECT COMMAND...: run COMMAND while the project's editor link points at a port that is closed for
# sure. The checks that need "the editor is open but its link does not answer" used the project's own port and failed
# falsely whenever another program listened there (an editor of a game with the same name, another test run). This
# takes a free port and keeps it bound without ever listening (nothing else can take it, and a connection to it is
# refused at once), writes it into AgentKit/project.json for the one command and puts the file back byte for byte.
# It ends with the command's exit code.
closed_port() { python3 -I -c '
import json, os, socket, subprocess, sys
proj, cmd = sys.argv[1], sys.argv[2:]
path = os.path.join(proj, "AgentKit", "project.json")
with open(path, "rb") as f:
    before = f.read()
holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
holder.bind(("127.0.0.1", 0))
port = holder.getsockname()[1]
cfg = json.loads(before.decode("utf-8"))
cfg.setdefault("editor", {})["port"] = port
cfg["editor"].pop("url", None)
code = 1
try:
    with open(path, "wb") as f:
        f.write(json.dumps(cfg, indent=2).encode("utf-8"))
    code = subprocess.call(cmd)
finally:
    with open(path, "wb") as f:
        f.write(before)
    holder.close()
sys.exit(code)
' "$@"; }
WROOT=${UAK_TEST_WORK:-$(python3 -I -B "$HERE/testpaths.py" --default-work)}
# an empty name would put the test projects in the filesystem root: stop (testpaths.py missing or broken)
[ -n "$WROOT" ] || { echo "integration_test: no scratch folder: $HERE/testpaths.py printed none (is it there?). Set UAK_TEST_WORK, or run tools/run_tests.sh"; exit 2; }
R=${UAK_IT_DIR:-$WROOT/it}
# the checks below paste paths into shell commands: a space, a quote or another special character breaks them
for p in "$HERE" "$FIX" "$R" "$BUNDLE"; do
  case "$p" in *[!A-Za-z0-9._/+@:,=~-]*)
    echo "integration_test: '$p' has a space, a quote or another special character in its path. Run the tests with"
    echo "tools/run_tests.sh, which then runs a copy of the tools from a scratch folder with a plain path."; exit 2 ;;
  esac
done
if [ -z "${UAK_IT_DIR:-}" ]; then scratch "$WROOT"; fi
scratch "$R"
R="$(cd "$R" && pwd)" && [ -n "$R" ] && [ "$R" != / ] || { echo "integration_test: cannot enter the scratch folder ${UAK_IT_DIR:-$WROOT/it}"; exit 2; }
# UAK_IT_SCRATCH_ONLY=1: stop here, after the scratch folder is made (test57 checks the refusals above with it)
if [ "${UAK_IT_SCRATCH_ONLY:-}" = 1 ]; then echo "integration_test: scratch folder $R"; exit 0; fi
find "$R" -mindepth 1 -maxdepth 1 ! -name .uak-test-work -exec rm -rf {} +
# the source tree the bundle carries (for the bridge unit tests) and the version every part must show
TREE="$R/tree"; ( cd "$R" && python3 -I -X utf8 "$BUNDLE" --extract "$TREE" > /dev/null 2>&1 )
V=${UAK_EXPECT_VERSION:-$( cd "$R" && python3 -I -X utf8 "$BUNDLE" --version 2>/dev/null | sed -n 's/^UE AgentKit \([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -n 1 )}
check "the bundle extracts its source tree and names its version ($V)" "test -f '$TREE/src/agentkit/__init__.py' && [ -n '$V' ]"

# ---------- A: 5.7 bridge, strict delegation, several agents ----------
A=$R/a57; mkdir -p "$A"; copy_project "$A"; cp "$BUNDLE" "$A/ue_agentkit_setup.cmd"
( cd "$A" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --agents claude,codex,cursor,gemini,copilot --editor-link bridge --allow-editor-config --delegation strict --graph-plugin > setup.log 2>&1 ); rc=$?
check "A setup exit 0 (rc=$rc)" "[ $rc = 0 ]"
check "A settings.json has PreToolUse uak hook" "grep -q 'hook pre-tool --agent claude' '$A/.claude/settings.json'"
check "A settings.json has SessionStart hook" "grep -q 'session-start' '$A/.claude/settings.json'"
check "A settings.json allows no visualize tools (7.8: the report is not drawn in the chat)" "! grep -q 'mcp__visualize' '$A/.claude/settings.json'"
check "A settings.json still denies .uasset edits" "grep -q 'Edit(\*\*/\*.uasset)' '$A/.claude/settings.json'"
check "A settings.json is valid JSON" "python3 -c 'import json;json.load(open(\"$A/.claude/settings.json\"))'"
check "A director role says strict" "grep -q 'Delegation is strict' '$A/AgentKit/roles/director.md' && grep -q 'Routing table' '$A/AgentKit/roles/director.md' && ! test -f '$A/.claude/agents/uak-director.md'"
check "A kit-doctor agent exists and is read-only" "grep -q 'disallowedTools: Agent, Task, Write, Edit, NotebookEdit' '$A/.claude/agents/uak-kit-doctor.md'"
check "A kit-doctor codex toml exists" "test -f '$A/.codex/agents/uak-kit-doctor.toml'"
check "A AGENTS.md inlines reporting rule" "grep -q 'The report goes to the owner.s overlay window, never into the chat' '$A/AGENTS.md' && grep -q 'Delegation is strict' '$A/AGENTS.md'"
check "A AGENTS.md within 12,000 characters (Devin/Windsurf limit)" "python3 -c 'import sys;n=len(open(sys.argv[1],encoding=\"utf-8\").read());assert n<=12000,n' '$A/AGENTS.md'"
check "A rules/reporting.md generated" "test -f '$A/AgentKit/rules/reporting.md'"
check "A report skill in claude + agents dirs (7.8: no touched-files-list)" "test -f '$A/.claude/skills/report/SKILL.md' && test -f '$A/.agents/skills/report/SKILL.md' && ! test -e '$A/.claude/skills/touched-files-list'"
check "A agent-safety: every agent of this project has hooks (9.9: Codex too), so the sentence names no agent and none is called hook-less" "grep -q 'Tool hooks enforce part of this' '$A/AgentKit/rules/agent-safety.md' && ! grep -q 'No hooks in' '$A/AgentKit/rules/agent-safety.md' && ! grep -q 'No hooks in' '$A/AGENTS.md'"
check "A editor-link rule links to scripting traps reference" "grep -q 'references/toolsets-and-python.md' '$A/AgentKit/rules/ue-editor-link.md' && grep -qi 'Editor Python and Blueprint graph traps' '$A/.claude/skills/uak-editor/references/toolsets-and-python.md'"
check "A search .ignore written and no VCS ignore file created" "test -f '$A/.ignore' && ! test -f '$A/.gitignore' && ! test -f '$A/.p4ignore'"
check "A area notes seeded per specialist, not for the Director" "test -f '$A/AgentKit/custom/notes/gameplay-engineer.md' && test -f '$A/AgentKit/custom/notes/code-reviewer.md' && ! test -f '$A/AgentKit/custom/notes/director.md' && grep -q '## Gotchas here' '$A/AgentKit/custom/notes/qa-engineer.md'"
check "A specialist footer names its own area notes" "grep -q 'Your area notes: .AgentKit/custom/notes/gameplay-engineer.md' '$A/.claude/agents/uak-gameplay-engineer.md' && grep -q 'custom/notes/gameplay-engineer.md' '$A/.codex/agents/uak-gameplay-engineer.toml'"
check "A read-only footer asks for notes in the report" "grep -q 'you are read-only' '$A/.claude/agents/uak-code-reviewer.md'"
check "A uak-graph-explain skill routed to the reviewer, not build-tools" "test -f '$A/.claude/skills/uak-graph-explain/SKILL.md' && grep -q 'uak-graph-explain' '$A/.claude/agents/uak-code-reviewer.md' && ! grep -q 'uak-graph-explain' '$A/.claude/agents/uak-build-tools-engineer.md'"
check "A director: crash first, task timer, graph explain" "grep -q 'logs --crash' '$A/AgentKit/roles/director.md' && grep -q 'before planning' '$A/AgentKit/roles/director.md' && grep -q 'uak start' '$A/AgentKit/roles/director.md' && grep -q 'uak-graph-explain' '$A/AgentKit/roles/director.md'"
check "A reporting rule: time and runs in the header" "grep -q 'report --facts' '$A/AgentKit/rules/reporting.md' && grep -q 'TIME | runs: ROLE N' '$A/.claude/skills/report/SKILL.md'"
check "A bridge screenshot unit tests (fake unreal: queue, deferred capture, pruning, hints)" "python3 -I -B '$HERE/test_graph_screenshot.py' '$TREE' > '$A/shot_unit.log' 2>&1"
check "A screenshot: bridge tool, plugin functions, rule and skill text" "grep -q 'ue_graph_screenshot' '$A/Plugins/AgentKitBridge/Content/Python/agentkit_bridge/tools.py' && grep -q 'ScreenshotGraph' '$A/Plugins/AgentKitGraph/Source/AgentKitGraph/Public/AgentKitGraphLibrary.h' && grep -q 'ue_graph_screenshot' '$A/AgentKit/rules/ue-graph-layout.md' && grep -q 'ue_graph_screenshot' '$A/.claude/skills/uak-graph-text/SKILL.md' && grep -q 'ue_graph_screenshot' '$A/.claude/agents/uak-blueprint-engineer.md'"
check "A bridge tools.py imports json (5.1 graph tools failed without it)" "grep -q '^import json' '$A/Plugins/AgentKitBridge/Content/Python/agentkit_bridge/tools.py'"
check "A graph plugin descriptor $V" "grep -q '\"VersionName\": \"$V\"' '$A/Plugins/AgentKitGraph/AgentKitGraph.uplugin'"
check "A graph plugin: build skill and editor reference name the self-test" "grep -q 'graph-selftest' '$A/.claude/skills/uak-build/SKILL.md' && grep -q 'graph-selftest' '$A/.claude/skills/uak-editor/references/toolsets-and-python.md'"
# other hosts' hook files
check "A cursor hooks.json written and valid" "python3 -c 'import json;d=json.load(open(\"$A/.cursor/hooks.json\"));assert d[\"version\"]==1;assert any(\"hook pre-tool --agent cursor\" in h[\"command\"] for h in d[\"hooks\"][\"preToolUse\"]);assert \"afterFileEdit\" in d[\"hooks\"]'"
check "A gemini settings hooks written" "python3 -c 'import json;d=json.load(open(\"$A/.gemini/settings.json\"));b=d[\"hooks\"][\"BeforeTool\"][0];assert b[\"matcher\"]==\"write_file|replace|run_shell_command\";assert b[\"hooks\"][0][\"timeout\"]==20000;assert \"--agent gemini\" in b[\"hooks\"][0][\"command\"];assert d[\"mcpServers\"][\"unreal-mcp\"]'"
check "A copilot hooks file written" "python3 -c 'import json;d=json.load(open(\"$A/.github/hooks/uak-agentkit.json\"));assert d[\"version\"]==1;e=d[\"hooks\"][\"preToolUse\"][0];assert e[\"type\"]==\"command\" and \"--agent copilot\" in e[\"bash\"] and \"uak.cmd\" in e[\"powershell\"] and e[\"timeoutSec\"]==20'"
check "A subagent hook events: claude, cursor, copilot (not gemini)" "python3 -c 'import json;c=json.load(open(\"$A/.claude/settings.json\"))[\"hooks\"];assert \"hook subagent-start --agent claude\" in c[\"SubagentStart\"][0][\"hooks\"][0][\"command\"];assert \"SubagentStop\" in c;k=json.load(open(\"$A/.cursor/hooks.json\"))[\"hooks\"];assert \"--cursor-event subagentStart\" in k[\"subagentStart\"][0][\"command\"];g=json.load(open(\"$A/.github/hooks/uak-agentkit.json\"))[\"hooks\"];assert \"subagentStop\" in g;m=json.load(open(\"$A/.gemini/settings.json\"))[\"hooks\"];assert not any(\"ubagent\" in x for x in m)'"
UG="python3 -I -X utf8 $A/AgentKit/tools/uak.py"
ghook() { ( cd "$A" && printf '%s' "$3" | $UG hook "$1" --agent "$2" ) > "$A/hook2.out" 2>&1; }
ghook pre-tool gemini '{"session_id":"g1","cwd":"'"$A"'","hook_event_name":"BeforeTool","tool_name":"write_file","tool_input":{"file_path":"Content/Maps/X.umap","content":"x"}}'
check "A gemini deny .umap write" "grep -q '\"decision\": \"deny\"' '$A/hook2.out'"
ghook pre-tool gemini '{"session_id":"g1","cwd":"'"$A"'","hook_event_name":"BeforeTool","tool_name":"run_shell_command","tool_input":{"command":"p4 submit -c 12"}}'
check "A gemini ask->deny with HUMAN_OK instructions" "grep -q 'deny' '$A/hook2.out' && grep -q 'UAK_HUMAN_OK=1' '$A/hook2.out'"
ghook pre-tool gemini '{"session_id":"g1","cwd":"'"$A"'","hook_event_name":"BeforeTool","tool_name":"run_shell_command","tool_input":{"command":"UAK_HUMAN_OK=1 p4 submit -c 12"}}'
check "A gemini HUMAN_OK override allowed ({})" "grep -qx '{}' '$A/hook2.out'"
check "A gemini override logged" "cd '$A' && $UG touched | grep -q 'human-ok override'"
ghook pre-tool gemini '{"session_id":"g1","cwd":"'"$A"'","hook_event_name":"BeforeTool","tool_name":"replace","tool_input":{"file_path":"Source/MyGame/Public/MyCharacter.h","old_string":"a","new_string":"b"}}'
check "A gemini plain edit allowed ({}; strict not enforced without subagent marker)" "grep -qx '{}' '$A/hook2.out'"
ghook pre-tool copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","toolName":"bash","toolArgs":"{\"command\":\"git push origin main\"}"}'
check "A copilot toolArgs string: ask on git push" "grep -q '\"permissionDecision\": \"ask\"' '$A/hook2.out'"
ghook pre-tool copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","toolName":"create","toolArgs":{"path":"Content/New.uasset","content":"x"}}'
check "A copilot deny .uasset create" "grep -q '\"permissionDecision\": \"deny\"' '$A/hook2.out'"
ghook pre-tool copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","toolName":"edit","toolArgs":{"path":"Source/MyGame/Public/MyCharacter.h"}}'
check "A copilot strict: director edit denied" "grep -q 'Delegation is strict' '$A/hook2.out'"
ghook pre-tool copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","agentId":"ag1","agentType":"uak-gameplay-engineer","toolName":"edit","toolArgs":{"path":"Source/MyGame/Public/MyCharacter.h"}}'
check "A copilot strict: specialist edit allowed" "! test -s '$A/hook2.out'"
ghook session-start copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","source":"startup"}'
check "A copilot session-start additionalContext" "grep -q '^{\"additionalContext\"' '$A/hook2.out'"
ghook pre-tool cursor '{"conversation_id":"k1","hook_event_name":"preToolUse","workspace_roots":["'"$A"'"],"cwd":"'"$A"'","tool_name":"edit_file","tool_input":{"target_file":"'"$A"'/Content/Maps/X.umap","code_edit":"x"}}'
check "A cursor preToolUse deny .umap" "grep -q '\"permission\": \"deny\"' '$A/hook2.out'"
ghook pre-tool cursor '{"conversation_id":"k1","hook_event_name":"preToolUse","cwd":"'"$A"'","tool_name":"run_terminal_cmd","tool_input":{"command":"p4 revert //..."}}'
check "A cursor shell ask->deny with instructions" "grep -q '\"permission\": \"deny\"' '$A/hook2.out' && grep -q 'UAK_HUMAN_OK' '$A/hook2.out'"
( cd "$A" && printf '%s' '{"conversation_id":"k1","hook_event_name":"afterFileEdit","cwd":"'"$A"'","file_path":"'"$A"'/Config/DefaultGame.ini","edits":[{"old_string":"a","new_string":"b"}]}' | $UG hook post-tool --agent cursor --cursor-event afterFileEdit > "$A/hook2.out" 2>&1 )
check "A cursor afterFileEdit logged" "cd '$A' && $UG touched | grep -q 'Config/DefaultGame.ini'"
ghook session-start cursor '{"conversation_id":"k1","hook_event_name":"sessionStart","cwd":"'"$A"'"}'
check "A cursor session-start additional_context" "grep -q 'additional_context' '$A/hook2.out'"
( cd "$A" && $UG touched --clear > /dev/null )
# 5.1: graph plugin
check "A graph plugin files written (CRLF)" "test -f '$A/Plugins/AgentKitGraph/AgentKitGraph.uplugin' && test -f '$A/Plugins/AgentKitGraph/Source/AgentKitGraph/AgentKitGraph.Build.cs' && test -f '$A/Plugins/AgentKitGraph/Source/AgentKitGraph/Public/AgentKitGraphLibrary.h' && test -f '$A/Plugins/AgentKitGraph/Source/AgentKitGraph/Private/AgentKitGraphLibrary.cpp' && file '$A/Plugins/AgentKitGraph/Source/AgentKitGraph/Private/AgentKitGraphLibrary.cpp' | grep -q CRLF"
check "A graph plugin enabled editor-only in .uproject" "python3 -c 'import json;ps={p[\"Name\"]:p for p in json.load(open(\"$A/MyGame.uproject\"))[\"Plugins\"]};assert ps[\"AgentKitGraph\"][\"TargetAllowList\"]==[\"Editor\"]'"
check "A graph plugin note printed" "grep -q 'AgentKitGraph (Plugins/AgentKitGraph/)' '$A/setup.log'"
check "A uak-graph-text skill routed to blueprint engineer" "test -f '$A/.claude/skills/uak-graph-text/SKILL.md' && grep -q 'uak-graph-text' '$A/.claude/agents/uak-blueprint-engineer.md' && grep -q 'uak-graph-text' '$A/.claude/agents/uak-ui-engineer.md' && ! grep -q 'uak-graph-text' '$A/.claude/agents/uak-build-tools-engineer.md'"
check "A skill says plugin installed branch" "grep -q 'With the plugin (do it yourself)' '$A/.claude/skills/uak-graph-text/SKILL.md' && grep -q 'ue_graph_import' '$A/AgentKit/rules/ue-graph-layout.md'"
# 6.0: Claude's read-only roles have a "tools" allowlist that names the bridge's read-only tools (they had them before
# by inheriting every tool); the reviewer's text still names the graph tools in a Blueprint-only project only
check "A reviewer read-only grants include graph read tools (bp-only only; hybrid has none outside Claude's tools line)" "! grep -v '^tools:' '$A/.claude/agents/uak-code-reviewer.md' | grep -q 'ue_graph_list' && grep -q '^tools:.*mcp__unreal-mcp__ue_graph_list' '$A/.claude/agents/uak-code-reviewer.md'"
check "A uak doctor: graph plugin not compiled warning" "cd '$A' && UAK_EDITOR_STATE=stopped python3 -I -X utf8 AgentKit/tools/uak.py doctor 2>&1 | grep -q 'AgentKitGraph.*not compiled'"
# 5.0: formatting rules and version
check "A version $V in setup header" "sed -n '30p' '$A/ue_agentkit_setup.cmd' | grep -q 'UE AgentKit $V '"
check "A uak --version $V" "python3 -I -X utf8 '$A/AgentKit/tools/uak.py' --version | grep -qx 'uak $V'"
check "A bridge uplugin and BRIDGE_VERSION $V" "grep -q 'BRIDGE_VERSION = \"$V\"' '$A/Plugins/AgentKitBridge/Content/Python/agentkit_bridge/settings.py' && grep -q '\"VersionName\": \"$V\"' '$A/Plugins/AgentKitBridge/AgentKitBridge.uplugin'"
check "A graph layout rule always-on in AGENTS.md (hybrid project)" "grep -q 'Unreal node graph layout and hygiene' '$A/AGENTS.md' && grep -q 'Branch-Row' '$A/AGENTS.md' && grep -q 'UseConstant=True' '$A/AGENTS.md'"
check "A graph layout rule file generated (old ue-blueprint-format absent)" "test -f '$A/AgentKit/rules/ue-graph-layout.md' && ! test -f '$A/AgentKit/rules/ue-blueprint-format.md' && grep -q 'Writing the layout into steps for the human' '$A/AgentKit/rules/ue-graph-layout.md' && grep -q 'Stage-Column Flow' '$A/AgentKit/rules/ue-graph-layout.md' && grep -q 'Control Rig' '$A/AgentKit/rules/ue-graph-layout.md' && grep -q 'MetaSounds' '$A/AgentKit/rules/ue-graph-layout.md'"
check "A code reviewer checks graph layout" "grep -q 'ue-graph-layout' '$A/.claude/agents/uak-code-reviewer.md' && grep -q 'Braces on their own line' '$A/.claude/agents/uak-code-reviewer.md'"
check "A blueprint engineer formats before compile" "grep -q 'Format before you compile' '$A/.claude/agents/uak-blueprint-engineer.md'"
check "A ue-cpp readability essentials (Source/AGENTS.md)" "grep -q 'Readable first' '$A/Source/AGENTS.md' && grep -q 'never reformat files you did not touch' '$A/Source/AGENTS.md'"
check "A ue-blueprint defers to the graph layout rule" "grep -q 'ue-graph-layout' '$A/AgentKit/rules/ue-blueprint.md' && ! grep -q 'Comment boxes on non-obvious logic' '$A/AgentKit/rules/ue-blueprint.md'"
check "A MAINTAINING.md is not written into the project" "! test -f '$A/AgentKit/MAINTAINING.md' && ! find '$A' -name MAINTAINING.md | grep -q ."
# idempotent re-run
( cd "$A" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > rerun.log 2>&1 ); rc=$?
check "A re-run exit 0" "[ $rc = 0 ]"
check "A re-run changes nothing" "grep -qE '^  [0-9]+ unchanged$' '$A/rerun.log' && ! grep -qE '[0-9]+ (create|update|delete)' '$A/rerun.log'"
# uak runtime checks
U="python3 -I -X utf8 $A/AgentKit/tools/uak.py"
check "A uak doctor runs (exit 0 or 1)" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor > doctor.log 2>&1; rc=\$?; [ \$rc = 0 ] || [ \$rc = 1 ]"
check "A uak doctor reports hooks installed" "grep -q 'hooks.*installed for claude' '$A/doctor.log'"
check "A uak doctor reports delegation strict" "grep -q 'delegation.*strict' '$A/doctor.log'"
check "A uak touched empty" "cd '$A' && $U touched | grep -q 'No touched files'"
# hook decisions
hook() { ( cd "$A" && printf '%s' "$2" | $U hook "$1" --agent claude ) > "$A/hook.out" 2>&1; cat "$A/hook.out"; }
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"PreToolUse","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Content/Maps/Lobby.umap","old_string":"a","new_string":"b"}}')
check "A hook denies .umap edit" "grep -q 'permissionDecision.: .deny' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"p4 submit -c 1234"}}')
check "A hook asks on p4 submit" "grep -q 'permissionDecision.: .ask' '$A/hook.out' && grep -q Perforce '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"git push origin main"}}')
check "A hook asks on git push" "grep -q 'permissionDecision.: .ask' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"git status --short && p4 opened"}}')
check "A hook allows git status (no output)" "! test -s '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/AgentKit/rules/ue-core.md"}}')
check "A hook denies editing generated rule" "grep -q 'deny' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Write","tool_input":{"file_path":"'"$A"'/AgentKit/custom/notes.md","content":"x"}}')
check "A hook allows custom/notes.md" "! test -s '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"Source/MyGame/Public/MyCharacter.h"}}')
check "A hook strict: director editing Source denied" "grep -q 'Delegation is strict' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_type":"uak-gameplay-engineer","agent_id":"x","tool_name":"Edit","tool_input":{"file_path":"Source/MyGame/Public/MyCharacter.h"}}')
check "A hook strict: specialist editing Source allowed" "! test -s '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-build-tools-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/MyGame.uproject"}}')
check "A hook asks on .uproject at balanced autonomy (specialist)" "grep -q 'ask' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/MyGame.uproject"}}')
check "A strict: director .uproject edit denied (deny beats ask)" "grep -q 'Delegation is strict' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Write","tool_input":{"file_path":"/etc/hosts"}}')
check "A hook asks outside workspace" "grep -q 'ask' '$A/hook.out'"
out=$(hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"cp foo.uasset Content/X.uasset"}}')
check "A hook denies shell write of .uasset" "grep -q 'deny' '$A/hook.out'"
out=$(hook pre-tool 'not json at all')
check "A hook fails open on garbage" "! test -s '$A/hook.out'"
out=$(hook post-tool '{"session_id":"s1","cwd":"'"$A"'","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Source/MyGame/Public/MyCharacter.h"},"tool_response":{}}')
out=$(hook post-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"p4 edit -c 1234 Source/MyGame/Public/MyCharacter.h"},"tool_response":{}}')
check "A touched log has entries" "cd '$A' && $U touched | grep -q 'Source/MyGame/Public/MyCharacter.h' && $U touched | grep -q 'uak-gameplay-engineer' && $U touched | grep -q 'p4 edit'"
check "A touched --json" "cd '$A' && $U touched --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"files\"][0][\"path\"]==\"Source/MyGame/Public/MyCharacter.h\"; assert len(d[\"vcs_commands\"])==1; assert len(d[\"blocked\"])>=5'"
out=$(hook session-start '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"startup"}')
check "A session-start gives additionalContext" "grep -q 'additionalContext' '$A/hook.out' && grep -q 'Delegation: strict' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-build-tools-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Plugins/AgentKitGraph/Source/AgentKitGraph/Private/AgentKitGraphLibrary.cpp"}}'
check "A hook denies editing the graph plugin" "grep -q 'deny' '$A/hook.out' && grep -q 'AgentKitGraph' '$A/hook.out'"
# --- review-fix checks ---
check "A hook commands use sh prefix" "grep -q '\${CLAUDE_PROJECT_DIR}.*exec sh \\\\\"\$d/AgentKit/tools/uak\\\\\" hook pre-tool' '$A/.claude/settings.json' && grep -q '\${GEMINI_PROJECT_DIR}.*exec sh \\\\\"\$d/AgentKit/tools/uak\\\\\" hook' '$A/.gemini/settings.json'"
check "A launchers executable" "test -x '$A/AgentKit/tools/uak' && test -x '$A/AgentKit/agentkit'"
check "A settings.json denies its own edit" "grep -q 'Edit(/.claude/settings.json)' '$A/.claude/settings.json'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"git status; cp /tmp/x.uasset Content/Hacked.uasset && git push"}}'
check "A chained: deny wins over ask" "grep -q 'permissionDecision.: .deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"p4 -c myws submit -d x"}}'
check "A p4 -c ws submit asks" "grep -q 'permissionDecision.: .ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"git -C /some/dir push origin main"}}'
check "A git -C dir push asks" "grep -q 'permissionDecision.: .ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"bash -c \"git push origin main\""}}'
check "A bash -c git push asks" "grep -q 'permissionDecision.: .ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"\"C:\\\\Program Files\\\\Perforce\\\\p4.exe\" submit -c 1"}}'
check "A quoted p4.exe path submit asks" "grep -q 'permissionDecision.: .ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"p4 reconcile -n Source/..."}}'
check "A p4 reconcile -n allowed" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"p4 reconcile Source/..."}}'
check "A p4 reconcile (real) asks" "grep -q 'ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"rm -f -r Saved/Logs"}}'
check "A rm -f -r Saved/Logs denied (Saved/) " "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"rm -f -r /tmp/scratch"}}'
check "A rm -f -r elsewhere asks (recursive delete)" "grep -q 'ask' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"chmod 644 README.md"}}'
check "A chmod 644 allowed in non-perforce project" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"cat Content/A.uasset > /tmp/x"}}'
check "A read of asset redirected to /tmp allowed" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-blueprint-engineer","tool_name":"Bash","tool_input":{"command":"rm Content/A.uasset"}}'
check "A rm of asset asks (deletion, specialist)" "grep -q 'ask' '$A/hook.out' && grep -q 'deleted' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"echo x > Saved/Config/x.ini"}}'
check "A shell write into Saved/ denied" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"sed -i s/strict/flexible/ AgentKit/project.json"}}'
check "A sed on project.json denied" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"cat > Source/MyGame/Public/Hack.h <<EOF\nx\nEOF"}}'
check "A strict: director heredoc into Source denied" "grep -q 'Delegation is strict' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"a1","agent_type":"general-purpose","tool_name":"Edit","tool_input":{"file_path":"Source/MyGame/Public/Hack.h"}}'
check "A strict: general-purpose subagent denied" "grep -q 'Delegation is strict' '$A/hook.out' && grep -q 'general-purpose' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/.claude/settings.json"}}'
check "A editing hook config asks" "grep -q 'ask' '$A/hook.out' && grep -q 'hook and permission configuration' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Write","tool_input":{"file_path":"'"$A"'/AgentKit/.local/touched.jsonl"}}'
check "A writing touched log denied" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"/tmp/intermediate/x.txt"}}'
check "A outside path with 'intermediate' asks (not deny)" "grep -q 'ask' '$A/hook.out' && ! grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Plugins/agentkitbridge/Content/Python/init_unreal.py"}}'
check "A bridge plugin path case-insensitive deny" "grep -q 'deny' '$A/hook.out'"
ghook pre-tool gemini '{"session_id":"g1","cwd":"'"$A"'","hook_event_name":"BeforeTool","tool_name":"run_shell_command","tool_input":{"command":"git push # UAK_HUMAN_OK=1"}}'
check "A HUMAN_OK marker only at start" "grep -q 'deny' '$A/hook2.out'"
( cd "$A" && printf '%s' '{"conversation_id":"k1","hook_event_name":"afterFileEdit","cwd":"'"$A"'","file_path":"'"$A"'/Config/DefaultInput.ini","edits":[]}' | $UG hook post-tool --agent cursor --cursor-event afterFileEdit > /dev/null 2>&1 )
check "A cursor edit attributed to unknown, not director" "cd '$A' && $UG touched | grep 'DefaultInput.ini' | grep -q 'unknown'"
check "A uak py --headless refuses while editor open" "cd '$A' && UAK_EDITOR_STATE=running $U py -c 'print(1)' --headless > p1.log 2>&1; [ \$? = 2 ] && grep -q 'headless editor beside' p1.log"
check "A uak py --headless --force dry-run adds -UserDir" "cd '$A' && UAK_EDITOR_STATE=running $U py -c 'print(1)' --headless --force --dry-run > p2.log 2>&1; grep -q 'UserDir=' p2.log"
check "A uak test dry-run adds engine-agnostic ini overrides" "cd '$A' && UAK_EDITOR_STATE=stopped $U test MyGame. --dry-run > t4.log 2>&1; grep -q 'EditorLayoutINI=' t4.log && grep -q 'ReportExportPath=' t4.log"
( cd "$A" && $U touched --clear > /dev/null )
# --- uak backup ---
check "A uak backup snapshots a source file" "cd '$A' && $U backup Source/MyGame/Public/MyCharacter.h > b1.log 2>&1 && grep -q 'snapshot  Source/MyGame/Public/MyCharacter.h' b1.log && ls AgentKit/.local/backups/*/Source/MyGame/Public/MyCharacter.h"
check "A uak backup --list shows it" "cd '$A' && $U backup --list | grep -q 'Source/MyGame/Public/MyCharacter.h'"
check "A uak backup --restore brings content back" "cd '$A' && cp Source/MyGame/Public/MyCharacter.h $R/orig_mc.h && echo '// changed' >> Source/MyGame/Public/MyCharacter.h && $U backup --restore Source/MyGame/Public/MyCharacter.h > b2.log 2>&1 && cmp -s Source/MyGame/Public/MyCharacter.h $R/orig_mc.h"
printf 'binary' > "$A/Content/Test.uasset"
check "A uak backup snapshots an asset" "cd '$A' && $U backup Content/Test.uasset > b3.log 2>&1 && ls AgentKit/.local/backups/*/Content/Test.uasset"
check "A asset restore refused while editor open (exit 2)" "cd '$A' && UAK_EDITOR_STATE=running $U backup --restore Content/Test.uasset > b4.log 2>&1; [ \$? = 2 ] && grep -q 'editor has this project open' b4.log"
check "A asset restore works with editor closed" "cd '$A' && UAK_EDITOR_STATE=stopped $U backup --restore Content/Test.uasset > b5.log 2>&1 && grep -q 'restored' b5.log"
check "A restore refuses a read-only file" "cd '$A' && chmod a-w Content/Test.uasset && UAK_EDITOR_STATE=stopped $U backup --restore Content/Test.uasset > b6.log 2>&1; rc=\$?; chmod u+w Content/Test.uasset; [ \$rc = 2 ] && grep -q 'read-only' b6.log"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-blueprint-engineer","tool_name":"Bash","tool_input":{"command":"cp Content/Test.uasset AgentKit/.local/backups/manual/Test.uasset"}}'
check "A hook allows asset copy into .local/backups" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-blueprint-engineer","tool_name":"Bash","tool_input":{"command":"cp Content/Test.uasset Content/Test_backup.uasset"}}'
check "A hook still denies asset copy inside Content" "grep -q 'deny' '$A/hook.out' && grep -q 'uak backup' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","tool_name":"Bash","tool_input":{"command":"uak backup Source/MyGame/Public/MyCharacter.h"}}'
check "A hook allows uak backup command" "! test -s '$A/hook.out'"
rm -f "$A/Content/Test.uasset"; ( cd "$A" && $U touched --clear > /dev/null )
check "A uak test refuses while editor open (bridge, no MCP) exit 3" "cd '$A' && cp AgentKit/project.json $R/pj_before.json && UAK_EDITOR_STATE=running closed_port '$A' $U test MyGame. > t1.log 2>&1; [ \$? = 3 ] && grep -q 'does not answer' t1.log && cmp -s AgentKit/project.json $R/pj_before.json"
check "A uak test headless dry-run adds -UserDir" "cd '$A' && UAK_EDITOR_STATE=stopped $U test MyGame. --dry-run > t2.log 2>&1; grep -q 'UserDir=' t2.log"
check "A uak test --shared-saved omits -UserDir" "cd '$A' && UAK_EDITOR_STATE=stopped $U test MyGame. --dry-run --shared-saved > t3.log 2>&1; ! grep -q 'UserDir=' t3.log"
check "A uak touched --clear" "cd '$A' && $U touched --clear && $U touched | grep -q 'No touched files'"
# --- 5.2: specialist runs and the task timer ---
check "A touched --new-task keeps the log and starts the timer" "cd '$A' && $U touched --new-task > nt.log 2>&1 && grep -q 'new task started' nt.log && python3 -c 'import json;d=json.load(open(\"$A/AgentKit/.local/session.json\"));assert d[\"task_started\"]'"
hook subagent-start '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"SubagentStart","agent_id":"a1","agent_type":"uak-gameplay-engineer"}'
check "A claude SubagentStart answers nothing" "! test -s '$A/hook.out'"
ghook subagent-start cursor '{"conversation_id":"k1","hook_event_name":"subagentStart","cwd":"'"$A"'","subagent_type":"uak-gameplay-engineer","task":"x"}'
check "A cursor reading the claude hook file: same run logged once" "cd '$A' && [ \$(grep -c subagent-start AgentKit/.local/touched.jsonl) = 1 ]"
ghook subagent-start copilot '{"sessionId":"c1","timestamp":1,"cwd":"'"$A"'","agentName":"uak-qa-engineer","agentDisplayName":"QA"}'
ghook subagent-stop copilot '{"sessionId":"c1","timestamp":2,"cwd":"'"$A"'","agentId":"x1","agentType":"custom","agentName":"uak-qa-engineer","response":"done","stopReason":"end_turn"}'
hook subagent-start '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"SubagentStart","agent_id":"a2","agent_type":"uak-gameplay-engineer"}'
hook subagent-stop '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"SubagentStop","stop_hook_active":false,"agent_id":"a2","agent_type":"uak-gameplay-engineer"}'
check "A SubagentStop answers nothing (never blocks a stop)" "! test -s '$A/hook.out'"
hook post-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"a2","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Source/MyGame/Public/MyCharacter.h"},"tool_response":{}}'
check "A touched --task --summary: time and runs per specialist" "cd '$A' && $U touched --task --summary > sum.log 2>&1 && grep -q '^Time ' sum.log && grep -q 'uak-gameplay-engineer 2' sum.log && grep -q 'uak-qa-engineer 1' sum.log && grep -q 'files 1' sum.log"
check "A touched --json carries the summary" "cd '$A' && $U touched --task --json | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"summary\"][\"runs\"][\"uak-gameplay-engineer\"]==2'"
check "A touched list does not show subagent events as files" "cd '$A' && ! $U touched | grep -q 'subagent-start'"
check "A old entries fall outside --task" "cd '$A' && sleep 1 && $U touched --new-task > /dev/null && $U touched --task --summary | grep -q 'runs: none recorded'"
check "A plain touched and --summary default to the current task; --all shows every task" "cd '$A' && $U touched --summary | grep -q 'runs: none recorded' && ! $U touched | grep -q 'MyCharacter.h' && $U touched --all | grep -q 'MyCharacter.h' && $U touched --all --summary | grep -q 'uak-gameplay-engineer 2'"
ghook subagent-start copilot '{"sessionId":"c2","cwd":"'"$A"'","agentName":"uak-ui-engineer"}'
ghook subagent-start copilot '{"sessionId":"c2","cwd":"'"$A"'","agentName":"uak-ai-engineer"}'
( cd "$A" && printf '%s' '{"sessionId":"c2","cwd":"'"$A"'","agentName":"uak-ui-engineer"}' | $UG hook subagent-start --agent claude > /dev/null 2>&1 )
( cd "$A" && printf '%s' '{"sessionId":"c2","cwd":"'"$A"'","agentName":"uak-ai-engineer"}' | $UG hook subagent-start --agent claude > /dev/null 2>&1 )
check "A interleaved cross-host starts are counted once each" "cd '$A' && $U touched --summary | grep -q 'uak-ai-engineer 1, uak-ui-engineer 1'"
hook subagent-stop '{"session_id":"s1","cwd":"'"$A"'","hook_event_name":"SubagentStop","agent_id":"x","agent_type":""}'
check "A an unnamed internal SubagentStop is not logged (not even under its run id)" "! test -s '$A/hook.out' && cd '$A' && ! grep -q '\"who\":\"x\"' AgentKit/.local/touched.jsonl"
check "A an unknown hook event fails open (exit 0)" "cd '$A' && printf '{}' | $U hook some-future-event --agent claude > /dev/null 2>&1"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"AgentKit/tools/uak touched --clear"}}'
check "A an agent clearing the touched log is asked" "grep -q 'ask' '$A/hook.out' && grep -q 'touched-files log' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"cp /tmp/BP_Copy.uasset Content/"}}'
check "A cp of an asset into a folder is denied" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"mv AgentKit/.local/touched.jsonl /tmp/t.jsonl"}}'
check "A mv of the touched log away is denied" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"cp /tmp/session.json AgentKit/.local"}}'
check "A cp into the existing .local folder (no slash) resolves the target file and denies" "grep -q 'deny' '$A/hook.out'"
mkdir -p "$A/Content/MapsR2"; printf x > "$A/Content/MapsR2/Arena.umap"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"cp -r Content/MapsR2 Content/MapsR2Copy"}}'
check "A recursive copy of a folder holding assets is denied" "grep -q 'deny' '$A/hook.out' && grep -q 'Arena.umap' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-gameplay-engineer","tool_name":"Bash","tool_input":{"command":"mv Source/MyGame/Public/MyCharacter.h Source/MyGame/Public/MyHero.h"}}'
check "A an in-project rename of a source file is not asked as a delete" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-gameplay-engineer","tool_name":"Bash","tool_input":{"command":"mv Source/MyGame/Public/MyCharacter.h /tmp/"}}'
check "A moving a source file out of the project asks (a delete there)" "grep -q 'ask' '$A/hook.out' && grep -q 'deleted or moved away' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"mv Content/MapsR2 /tmp/"}}'
check "A moving an asset folder out of Content asks or denies" "grep -q 'deny\|ask' '$A/hook.out'"
rm -rf "$A/Content/MapsR2"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Write","tool_input":{"file_path":"'"$A"'/AgentKit/.local/session.json","content":"{}"}}'
check "A hook denies writing session.json" "grep -q 'deny' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"echo {} > AgentKit/.local/session.json"}}'
check "A hook denies a shell write to session.json" "grep -q 'deny' '$A/hook.out'"
# --- 5.2: crash watch ---
mkdir -p "$A/Saved/Crashes/UECC-Linux-OLD_0000"; days_old 3 "$A/Saved/Crashes/UECC-Linux-OLD_0000"
check "A crash older than the baseline is not announced" "cd '$A' && $U info > i0.log 2>&1 && ! grep -q '^Crash' i0.log"
mkdir -p "$A/Saved/Crashes/UECC-Linux-NEW_0001"
printf '<?xml version="1.0"?><FGenericCrashContext><RuntimeProperties><ErrorMessage>Assertion failed: Ptr != nullptr [File:Door.cpp] [Line: 87]</ErrorMessage></RuntimeProperties></FGenericCrashContext>' > "$A/Saved/Crashes/UECC-Linux-NEW_0001/CrashContext.runtime-xml"
check "A uak info lists the new crash with its error" "cd '$A' && $U info > i1.log 2>&1 && grep -q '^Crash .*UECC-Linux-NEW_0001.*Assertion failed: Ptr' i1.log"
check "A uak info --json carries the crash" "cd '$A' && $U info --json | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"crashes\"][\"new\"][0][\"key\"]==\"UECC-Linux-NEW_0001\"'"
check "A uak doctor warns about the new crash" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor 2>&1 | grep -q 'crashes.*1 not looked at yet'"
hook session-start '{"session_id":"s2","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"startup"}'
check "A session start announces the crash" "grep -q 'NEW CRASH' '$A/hook.out' && grep -q 'logs --crash' '$A/hook.out' && grep -q 'Assertion failed' '$A/hook.out'"
hook session-start '{"session_id":"s3","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"startup"}'
check "A the next session start repeats it until someone looks" "grep -q 'NEW CRASH' '$A/hook.out' && cd '$A' && $U info | grep -q '^Crash'"
check "A uak logs --crash shows the new crash and marks it seen" "cd '$A' && $U logs --crash > lc0.log 2>&1 && grep -q 'New crash .*UECC-Linux-NEW_0001' lc0.log && grep -q 'Assertion failed' lc0.log"
hook session-start '{"session_id":"s4","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"startup"}'
check "A after logs --crash the session start is quiet" "! grep -q 'NEW CRASH' '$A/hook.out' && grep -q 'Task timer' '$A/hook.out'"
mkdir -p "$A/Saved/Crashes/UECC-Linux-ENS_0002" "$A/Saved/Crashes/UECC-Linux-HANG_0003"
printf '<FGenericCrashContext><RuntimeProperties><CrashType>Ensure</CrashType><ErrorMessage>Ensure condition failed: Foo</ErrorMessage></RuntimeProperties></FGenericCrashContext>' > "$A/Saved/Crashes/UECC-Linux-ENS_0002/CrashContext.runtime-xml"
printf '<FGenericCrashContext><RuntimeProperties><CrashType>Hang</CrashType><ErrorMessage>Hang detected on GameThread</ErrorMessage></RuntimeProperties></FGenericCrashContext>' > "$A/Saved/Crashes/UECC-Linux-HANG_0003/CrashContext.runtime-xml"
check "A an ensure report is not announced, a hang is labelled" "cd '$A' && $U info > ie.log 2>&1 && ! grep -q 'ENS_0002' ie.log && grep -q '^Crash .*hang report UECC-Linux-HANG_0003' ie.log"
( cd "$A" && $U logs --crash > /dev/null 2>&1 )
sleep 1; mkdir -p "$A/Saved/Crashes/UECC-Linux-TWO_A"
printf '<FGenericCrashContext><RuntimeProperties><CrashType>Crash</CrashType><ErrorMessage>First crash A</ErrorMessage><CallStack>FrameA1
FrameA2</CallStack></RuntimeProperties></FGenericCrashContext>' > "$A/Saved/Crashes/UECC-Linux-TWO_A/CrashContext.runtime-xml"
sleep 1
mkdir -p "$A/Saved/Crashes/UECC-Linux-TWO_B"; printf '<FGenericCrashContext><RuntimeProperties><CrashType>Crash</CrashType><ErrorMessage>Second crash B</ErrorMessage><CallStack>FrameB1</CallStack></RuntimeProperties></FGenericCrashContext>' > "$A/Saved/Crashes/UECC-Linux-TWO_B/CrashContext.runtime-xml"
check "A two new crashes: the newest in full, the older with its reason and call stack" "cd '$A' && $U logs --crash > lc2.log 2>&1 && grep -q 'First crash A' lc2.log && grep -q 'FrameA1' lc2.log && grep -q 'New crash .*UECC-Linux-TWO_B' lc2.log && grep -q 'FrameB1' lc2.log"
mkdir -p "$A/Saved/Logs"; printf 'Log file open, 11/05/26 10:00:00\n[2026.11.05-10.00.02:000][  0]LogLiveCoding: Display: fatal error C1083: Cannot open include file\n' > "$A/Saved/Logs/MyGame.log"
check "A a compiler fatal error in the log is not a crash" "cd '$A' && $U info > i2.log 2>&1 && ! grep -q '^Crash' i2.log"
printf '[2026.11.05-10.00.05:000][  0]LogWindows: Error: === Critical error: ===\n[2026.11.05-10.00.05:000][  0]LogWindows: Error: Fatal error: [File:Door.cpp] [Line: 12]\n' >> "$A/Saved/Logs/MyGame.log"
check "A a fatal editor log line without a crash folder is announced" "cd '$A' && $U info > i3.log 2>&1 && grep -q '^Crash .*fatal error in MyGame.log' i3.log"
check "A uak logs --crash shows the log-only crash, not an old folder" "cd '$A' && $U logs --crash > lc.log 2>&1 && grep -q 'Fatal error in .*MyGame.log (no crash report)' lc.log && grep -q 'Critical error' lc.log && ! grep -q 'UECC-Linux-NEW_0001' lc.log && $U info > i4.log 2>&1 && ! grep -q '^Crash' i4.log"
check "A uak logs --crash with nothing new names the newest report as not new" "cd '$A' && $U logs --crash | grep -q '^No new crash'"
rm -rf "$A/Saved/Crashes" "$A/Saved/Logs"
# --- 5.2: graph self-test (fake editor runs the script against a fake unreal module) ---
FU="$FIX/fake_unreal"
check "A graph-selftest without compiled binaries is exit 3 with the full-build hint" "cd '$A' && UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs-1.log 2>&1; [ \$? = 3 ] && grep -q 'Live Coding cannot add' gs-1.log"
mkdir -p "$A/Plugins/AgentKitGraph/Binaries/Linux"; touch "$A/Plugins/AgentKitGraph/Binaries/Linux/libUnrealEditor-AgentKitGraph.so"
check "A graph-selftest dry run is headless with an isolated Saved/" "cd '$A' && UAK_EDITOR_STATE=stopped $U graph-selftest --dry-run > gs0.log 2>&1; grep -q 'run=pythonscript' gs0.log && grep -q 'UserDir=' gs0.log"
check "A graph-selftest passes (headless, fake editor that snaps to the grid)" "cd '$A' && UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs1.log 2>&1 && grep -q 'PASS' gs1.log && grep -q 'moved to 1232,560' gs1.log && grep -q 'deleted' gs1.log && grep -q 'Run on Server' gs1.log && grep -q 'SelfTestFlag replicated' gs1.log && ! grep -q 'skipped' gs1.log"
check "A graph-selftest --json lists every step" "cd '$A' && UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest --json 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"ok\"] and len(d[\"steps\"])==18 and not d[\"skipped\"], d'"
check "A doctor shows the self-test passed" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor 2>&1 | grep -q 'graph self-test.*passed'"
check "A graph-selftest: a step that fails is reported (exit 1)" "cd '$A' && UAK_FAKE_GRAPH=nomove UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs2.log 2>&1; [ \$? = 1 ] && grep -q 'FAIL *set_positions' gs2.log"
check "A doctor shows the failed self-test" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor 2>&1 | grep -q 'graph self-test.*FAILED.*set_positions'"
check "A graph-selftest: library missing is exit 3 with a build hint" "cd '$A' && UAK_FAKE_GRAPH=missing UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs3.log 2>&1; [ \$? = 3 ] && grep -q 'AgentKitGraphLibrary is missing' gs3.log && grep -q 'uak build' gs3.log"
check "A graph-selftest: a plugin built from 5.1 sources is caught (exit 3)" "cd '$A' && UAK_FAKE_GRAPH=old UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs6.log 2>&1; [ \$? = 3 ] && grep -q 'predates graph screenshots' gs6.log"
check "A graph-selftest: no report from the editor is exit 1" "cd '$A' && UAK_EDITOR_STATE=stopped $U graph-selftest > gs4.log 2>&1; [ \$? = 1 ] && grep -q 'printed no report' gs4.log"
check "A doctor does not keep an old pass after a run with no report" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor 2>&1 | grep -q 'graph self-test.*FAILED.*no report'"
check "A graph-selftest: a headless timeout is exit 124" "cd '$A' && UAK_FAKE_SLEEP=5 UAK_EDITOR_STATE=stopped $U graph-selftest --timeout 1 > gs7.log 2>&1; [ \$? = 124 ] && grep -q 'timed out' gs7.log"
check "A graph-selftest refuses during Play In Editor" "cd '$A' && UAK_FAKE_GRAPH=pie UAK_FAKE_UNREAL='$FU' UAK_EDITOR_STATE=stopped $U graph-selftest > gs8.log 2>&1; [ \$? = 1 ] && grep -q 'Play In Editor is running' gs8.log"
check "A graph-selftest --headless refusal names its own command" "cd '$A' && UAK_EDITOR_STATE=running $U graph-selftest --headless > gs9.log 2>&1; [ \$? = 2 ] && grep -q 'uak graph-selftest --live' gs9.log"
python3 -c "import sys;open(sys.argv[1],'wb').write(b'\0'*2048+b'ListGraphs ListNodes')" "$A/Plugins/AgentKitGraph/Binaries/Linux/libUnrealEditor-AgentKitGraph.so"
check "A doctor flags a plugin binary built from older sources" "cd '$A' && UAK_EDITOR_STATE=stopped $U doctor 2>&1 | grep -q 'AgentKitGraph.*compiled from older sources.*ScreenshotGraph'"
check "A graph-selftest while the editor runs goes live (bridge, no MCP: exit 3)" "cd '$A' && UAK_EDITOR_STATE=running closed_port '$A' $U graph-selftest > gs5.log 2>&1; [ \$? = 3 ]"
rm -rf "$A/Plugins/AgentKitGraph/Binaries"
# --- 5.3: uak start, handoff note, compaction reminder, task undo ---
check "A uak start marks the task and reports state" "cd '$A' && $U start 'add HUD counter' > st.log 2>&1 && grep -q '^Task: add HUD counter' st.log && grep -q 'No version control detected' st.log && python3 -c 'import json;d=json.load(open(\"$A/AgentKit/.local/session.json\"));assert d[\"task_name\"]==\"add HUD counter\"'"
check "A uak start --json" "cd '$A' && $U start 'add HUD counter' --json | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"task\"]==\"add HUD counter\" and d[\"vcs\"]==\"none\"'"
check "A uak cl outside Perforce: exit 3, nothing changes" "cd '$A' && $U cl 'x' > cl0.log 2>&1; [ \$? = 3 ] && grep -q 'Perforce feature' cl0.log"
hook stop '{"session_id":"s5","cwd":"'"$A"'","hook_event_name":"Stop","stop_hook_active":false}'
check "A Stop hook answers nothing and writes the handoff note" "! test -s '$A/hook.out' && grep -q '^# Handoff note' '$A/AgentKit/.local/handoff.md' && grep -q 'Task: add HUD counter' '$A/AgentKit/.local/handoff.md'"
check "A handoff --open adds an item" "cd '$A' && $U handoff --open 'wire the HUD counter to the game mode' | grep -q '1) wire the HUD counter'"
check "A handoff shows the item" "cd '$A' && $U handoff | grep -q '^1. wire the HUD counter'"
hook session-start '{"session_id":"s6","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"startup"}'
check "A session start names the last handoff and its open items" "grep -q 'Last handoff note' '$A/hook.out' && grep -q 'wire the HUD counter' '$A/hook.out'"
hook session-start '{"session_id":"s6","cwd":"'"$A"'","hook_event_name":"SessionStart","source":"compact"}'
check "A after compaction: the digest and the task state, not the normal start text; it ends with the sign that the hooks run" "grep -q 'Current task: add HUD counter' '$A/hook.out' && grep -q 'wire the HUD counter' '$A/hook.out' && ! grep -q 'Task timer:' '$A/hook.out' && ! grep -q 'Hooks deny edits' '$A/hook.out' && grep -q 'hooks are active for this project (this reminder came from them)' '$A/hook.out' && grep -q 'digest.md' '$A/hook.out'"
check "A the digest file is generated and protected" "test -s '$A/AgentKit/tools/digest.md'"
check "A the digest is in the manifest and the uak-task skill is installed" "grep -q 'AgentKit/tools/digest.md' '$A/AgentKit/manifest.json' && test -f '$A/.claude/skills/uak-task/SKILL.md' && test -f '$A/.agents/skills/uak-task/SKILL.md'"
check "A new hook events carry short timeouts" "python3 -c 'import json;c=json.load(open(\"$A/.claude/settings.json\"))[\"hooks\"];assert c[\"Stop\"][0][\"hooks\"][0][\"timeout\"]==10;g=json.load(open(\"$A/.github/hooks/uak-agentkit.json\"))[\"hooks\"];assert g[\"agentStop\"][0][\"timeoutSec\"]==10;m=json.load(open(\"$A/.gemini/settings.json\"))[\"hooks\"];assert m[\"SessionEnd\"][0][\"hooks\"][0][\"timeout\"]==10000'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Write","tool_input":{"file_path":"'"$A"'/AgentKit/.local/handoff.md","content":"x"}}'
check "A writing the handoff note directly is denied" "grep -q 'deny' '$A/hook.out'"
check "A handoff --done removes the item" "cd '$A' && $U handoff --done 1 | grep -q 'Open items now: none'"
ghook session-end copilot '{"sessionId":"c9","cwd":"'"$A"'","reason":"complete"}'
check "A Copilot sessionEnd answers nothing" "! test -s '$A/hook2.out'"
ghook session-end gemini '{"session_id":"g9","cwd":"'"$A"'","hook_event_name":"SessionEnd"}'
check "A Gemini SessionEnd answers {}" "grep -qx '{}' '$A/hook2.out'"
hook pre-compact '{"session_id":"s6","cwd":"'"$A"'","hook_event_name":"PreCompact","trigger":"auto"}'
check "A PreCompact answers nothing" "! test -s '$A/hook.out'"
ghook pre-compact copilot '{"sessionId":"c9","cwd":"'"$A"'","trigger":"auto"}'
check "A Copilot preCompact answers nothing" "! test -s '$A/hook2.out'"
( cd "$A" && printf '%s' '{"conversation_id":"k1","hook_event_name":"stop","status":"completed","cwd":"'"$A"'"}' | $UG hook stop --agent cursor --cursor-event stop > "$A/hook2.out" 2>&1 )
check "A Cursor stop answers nothing (no follow-up)" "! test -s '$A/hook2.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/AgentKit/tools/digest.md"}}'
check "A editing the digest is denied" "grep -q 'deny' '$A/hook.out'"
check "A uak cl with no arguments outside Perforce: exit 3" "cd '$A' && $U cl > cl00.log 2>&1; [ \$? = 3 ]"
check "A info --json carries the task name" "cd '$A' && $U info --json | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"session\"][\"task_name\"]==\"add HUD counter\"'"
check "A abbreviated options are refused (no --rest --tas)" "cd '$A' && $U backup --rest --tas > ab.log 2>&1; [ \$? = 2 ]"
check "A hook files carry the handoff events" "python3 -c 'import json;c=json.load(open(\"$A/.claude/settings.json\"))[\"hooks\"];assert \"hook stop --agent claude\" in c[\"Stop\"][0][\"hooks\"][0][\"command\"] and \"SessionEnd\" in c and \"PreCompact\" in c;g=json.load(open(\"$A/.github/hooks/uak-agentkit.json\"))[\"hooks\"];assert \"agentStop\" in g and \"sessionEnd\" in g;k=json.load(open(\"$A/.cursor/hooks.json\"))[\"hooks\"];assert \"stop\" in k and \"sessionEnd\" in k;m=json.load(open(\"$A/.gemini/settings.json\"))[\"hooks\"];assert \"SessionEnd\" in m'"
# task undo
( cd "$A" && $U start 'undo test' > /dev/null 2>&1 && cp Config/DefaultEngine.ini $R/uak_orig_engine.ini && $U backup Config/DefaultEngine.ini > /dev/null 2>&1 && echo ';first change' >> Config/DefaultEngine.ini && sleep 1 && $U backup Config/DefaultEngine.ini > /dev/null 2>&1 && echo ';second change' >> Config/DefaultEngine.ini )
hook post-tool '{"session_id":"s7","cwd":"'"$A"'","agent_id":"g1","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Config/DefaultEngine.ini"},"tool_response":{}}'
hook post-tool '{"session_id":"s7","cwd":"'"$A"'","agent_id":"g1","agent_type":"uak-gameplay-engineer","tool_name":"Write","tool_input":{"file_path":"'"$A"'/Source/MyGame/Public/NewThing.h"},"tool_response":{}}'
check "A task undo --dry-run lists, changes nothing" "cd '$A' && $U backup --restore --task --dry-run > ud0.log 2>&1 && grep -q 'would restore  Config/DefaultEngine.ini' ud0.log && grep -q 'NewThing.h' ud0.log && grep -q 'second change' Config/DefaultEngine.ini"
check "A task undo restores the earliest snapshot of the task" "cd '$A' && $U backup --restore --task > ud1.log 2>&1 && cmp -s Config/DefaultEngine.ini $R/uak_orig_engine.ini && grep -q 'before-undo' ud1.log"
check "A the undo can be undone (the pre-undo version is a snapshot)" "cd '$A' && $U backup --list Config/DefaultEngine.ini | grep -q 'before-undo'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"AgentKit/tools/uak backup --restore --task"}}'
check "A an agent undoing a whole task is asked" "grep -q 'ask' '$A/hook.out' && grep -q 'dry-run' '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"AgentKit/tools/uak backup --restore Config/DefaultEngine.ini"}}'
check "A a single-file restore is still not asked" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"AgentKit/tools/uak backup --restore --task --dry-run"}}'
check "A the task-undo dry run is not asked" "! test -s '$A/hook.out'"
hook pre-tool '{"session_id":"s1","cwd":"'"$A"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Bash","tool_input":{"command":"AgentKit/tools/uak backup --restore --task --dry-run && AgentKit/tools/uak backup --restore --task"}}'
check "A a dry run chained with the real undo is still asked" "grep -q 'ask' '$A/hook.out'"
( cd "$A" && $U handoff --open 'carry me over' > /dev/null 2>&1 && $U start 'undo refuse' > /dev/null 2>&1 )
check "A open items survive a new task" "cd '$A' && $U handoff | grep -q 'carry me over'"
hook post-tool '{"session_id":"s8","cwd":"'"$A"'","agent_id":"g1","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$A"'/Config/DefaultEngine.ini"},"tool_response":{}}'
( cd "$A" && sleep 1 && $U backup Config/DefaultEngine.ini > /dev/null 2>&1 )
check "A task undo refuses a file changed before its first snapshot (exit 1)" "cd '$A' && $U backup --restore --task > ud2.log 2>&1; [ \$? = 1 ] && grep -q 'before its first snapshot' ud2.log && grep -q \"Undoing task 'undo refuse'\" ud2.log"
( cd "$A" && $U handoff --clear-open > /dev/null 2>&1 )
# custom overrides: skills+ and skill routing
mkdir -p "$A/AgentKit/custom/roles" "$A/AgentKit/custom/skills/my-skill"
printf -- '---\nid: gameplay-engineer\nskills+: [my-skill]\nrules-: [ue-version-notes]\n---\n' > "$A/AgentKit/custom/roles/gameplay-engineer.md"
printf -- '---\nname: my-skill\ndescription: "Use when testing custom skill routing."\nroles: [blueprint-engineer]\n---\n# My skill\nRun `{{ paths.uak }} info`.\n' > "$A/AgentKit/custom/skills/my-skill/SKILL.md"
printf -- '---\nroles: [gameplay-engineer]\n---\n# Combat notes\n' > "$A/AgentKit/custom/notes/combat.md"
printf -- '# Lore, for the Director\n' > "$A/AgentKit/custom/notes/lore.md"
echo 'MY OWN NOTE' >> "$A/AgentKit/custom/notes/gameplay-engineer.md"
( cd "$A" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > regen.log 2>&1 ); rc=$?
check "A regen with custom overrides exit 0" "[ $rc = 0 ]"
check "A skills+ appended to gameplay-engineer" "grep -q 'my-skill' '$A/.claude/agents/uak-gameplay-engineer.md' && grep -q 'uak-build' '$A/.claude/agents/uak-gameplay-engineer.md'"
check "A rules- removed ue-version-notes from gameplay-engineer" "! grep -q 'ue-version-notes' '$A/.claude/agents/uak-gameplay-engineer.md'"
check "A skill roles: routed to blueprint-engineer" "grep -q 'my-skill' '$A/.claude/agents/uak-blueprint-engineer.md'"
check "A skill not routed to qa-engineer" "! grep -q 'my-skill' '$A/.claude/agents/uak-qa-engineer.md'"
check "A generated SKILL.md has no roles: key" "test -f '$A/.claude/skills/my-skill/SKILL.md' && ! grep -q '^roles:' '$A/.claude/skills/my-skill/SKILL.md' && grep -q 'AgentKit/tools/uak info' '$A/.claude/skills/my-skill/SKILL.md'"
check "A regen produced no warnings" "! grep -qi 'warning' '$A/regen.log'"
check "A area notes: routed file in the gameplay engineer's footer only" "grep -q 'custom/notes/combat.md' '$A/.claude/agents/uak-gameplay-engineer.md' && ! grep -q 'combat.md' '$A/.claude/agents/uak-qa-engineer.md'"
check "A area notes: a file without roles is listed for the Director" "grep -q 'custom/notes/lore.md' '$A/AGENTS.md'"
check "A area notes: a regen keeps the human's own notes" "grep -q 'MY OWN NOTE' '$A/AgentKit/custom/notes/gameplay-engineer.md'"
printf -- '---\nid: ai-engineer\nname: AI Engineer\ntier: specialist\ndescription: "Use for AI."\nskills+: [my-skill]\n---\n## Mission\nBody override without requires.\n\nYou are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your report.\n' > "$A/AgentKit/custom/roles/ai-engineer.md"
printf -- '---\nid: qa-engineer\nskills +: [x]\n---\n' > "$A/AgentKit/custom/roles/broken.md"
printf -- '---\nname: typo-skill\ndescription: "Use when testing warnings."\nroles: [gamplay-engineer]\n---\n# x\n' > "$A/AgentKit/custom/skills/typo-skill/SKILL.md" 2>/dev/null || { mkdir -p "$A/AgentKit/custom/skills/typo-skill"; printf -- '---\nname: typo-skill\ndescription: "Use when testing warnings."\nroles: [gamplay-engineer]\n---\n# x\n' > "$A/AgentKit/custom/skills/typo-skill/SKILL.md"; }
( cd "$A" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > regen2.log 2>&1 ); rc=$?
check "A regen2 exit 0 despite broken custom frontmatter" "[ $rc = 0 ]"
check "A body override without requires is active (ai-engineer present without features:ai)" "test -f '$A/.claude/agents/uak-ai-engineer.md' && grep -q 'my-skill' '$A/.claude/agents/uak-ai-engineer.md'"
check "A broken frontmatter warned, not crashed" "grep -q 'ignoring custom role' '$A/regen2.log'"
check "A unknown role in skill roles: warned" "grep -q 'unknown role' '$A/regen2.log'"
check "A --doctor shows roster warnings" "cd '$A' && python3 -I -X utf8 ue_agentkit_setup.cmd --engine '$FIX/UE_5.7' --doctor 2>&1 | grep -q 'unknown role'"
rm -f "$A/AgentKit/custom/roles/ai-engineer.md" "$A/AgentKit/custom/roles/broken.md"; rm -rf "$A/AgentKit/custom/skills/typo-skill"
check "A bogus delegation value refused" "cd '$A' && printf '{\"delegation\": \"bogus\"}' > ans.json && python3 -I -X utf8 ue_agentkit_setup.cmd --engine '$FIX/UE_5.7' --yes --answers ans.json > bogus.log 2>&1; [ \$? = 3 ] && grep -q 'not one of flexible, strict' bogus.log"
# uninstall
( cd "$A" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --uninstall > uninst.log 2>&1 ); rc=$?
check "A uninstall exit 0" "[ $rc = 0 ]"
check "A uninstall removed .claude/agents and AGENTS.md" "! test -d '$A/.claude/agents' && ! test -f '$A/AGENTS.md'"
check "A uninstall restored .uproject plugins" "python3 -c 'import json;ps=[p[\"Name\"] for p in json.load(open(\"$A/MyGame.uproject\"))[\"Plugins\"]];assert \"AgentKitBridge\" not in ps and \"AgentKitGraph\" not in ps'"
check "A uninstall removed the graph plugin files" "! test -d '$A/Plugins/AgentKitGraph'"
check "A uninstall removed .claude/settings.json entirely" "! test -f '$A/.claude/settings.json'"
check "A uninstall removed .gemini/settings.json entirely" "! test -f '$A/.gemini/settings.json'"
check "A uninstall kept custom/" "test -f '$A/AgentKit/custom/notes.md' && test -f '$A/AgentKit/custom/roles/gameplay-engineer.md'"
check "A uninstall kept the area notes" "test -f '$A/AgentKit/custom/notes/gameplay-engineer.md' && grep -q 'MY OWN NOTE' '$A/AgentKit/custom/notes/gameplay-engineer.md'"
check "A uninstall removed copilot hooks file and cursor hooks" "! test -f '$A/.github/hooks/uak-agentkit.json' && ( ! test -f '$A/.cursor/hooks.json' || ! grep -q uak '$A/.cursor/hooks.json' )"
check "A uninstall left gemini settings without uak hooks" "! test -f '$A/.gemini/settings.json' || ! grep -q 'uak-agentkit' '$A/.gemini/settings.json'"

# ---------- B: 5.7 bridge with uplugin activation ----------
B=$R/b57; mkdir -p "$B"; copy_project "$B"; cp "$BUNDLE" "$B/ue_agentkit_setup.cmd"
( cd "$B" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude --editor-link bridge --allow-editor-config --bridge-activation uplugin --no-hooks > setup.log 2>&1 ); rc=$?
check "B setup exit 0" "[ $rc = 0 ]"
check "B .uproject untouched (no AgentKitBridge entry)" "python3 -c 'import json;ps=[p[\"Name\"] for p in json.load(open(\"$B/MyGame.uproject\"))[\"Plugins\"]];assert \"AgentKitBridge\" not in ps'"
check "B .uplugin EnabledByDefault true" "grep -q '\"EnabledByDefault\": true' '$B/Plugins/AgentKitBridge/AgentKitBridge.uplugin'"
check "B no hooks written" "! grep -q 'hook pre-tool' '$B/.claude/settings.json'"
check "B CLAUDE.md has no hooks line" "! grep -q 'Hooks in' '$B/CLAUDE.md'"
check "B note explains uplugin activation" "grep -q 'EnabledByDefault' '$B/setup.log'"
( cd "$B" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > rerun.log 2>&1 ); rc=$?
check "B re-run changes nothing" "! grep -qE '[0-9]+ (create|update|delete)' '$B/rerun.log'"
UB="python3 -I -X utf8 $B/AgentKit/tools/uak.py"
check "B uak doctor sees AgentKitBridge enabled via uplugin" "cd '$B' && UAK_EDITOR_STATE=stopped $UB doctor > doctor.log 2>&1; grep -q 'AgentKitBridge.*ok\|ok.*AgentKitBridge' doctor.log"
check "B uak doctor says hooks off" "grep -q 'hooks.*off in project.json' '$B/doctor.log'"
check "B timer works without hooks (runs: none recorded)" "cd '$B' && $UB touched --new-task > /dev/null 2>&1 && $UB touched --task --summary | grep -q '^Time .*runs: none recorded'"
check "B no subagent hooks without hooks" "! grep -q 'SubagentStart' '$B/.claude/settings.json'"
check "B no hooks: the first uak info stores a crash baseline" "cd '$B' && $UB info > /dev/null 2>&1 && python3 -c 'import json;assert \"crash_baseline\" in json.load(open(\"$B/AgentKit/.local/session.json\"))'"
python3 -c "import json,sys,time;p=sys.argv[1];d=json.load(open(p));d['crash_baseline']=time.time()-4*86400;json.dump(d,open(p,'w'))" "$B/AgentKit/.local/session.json"
mkdir -p "$B/Saved/Crashes/UECC-Linux-WKND_0000"; days_old 3 "$B/Saved/Crashes/UECC-Linux-WKND_0000"
check "B no hooks: a crash from three days ago (after the stored baseline) is still listed" "cd '$B' && $UB info | grep -q '^Crash .*UECC-Linux-WKND_0000'"
rm -rf "$B/Saved/Crashes"
check "B reporting rule without hooks: time only" "grep -q 'without hooks no specialist runs are recorded' '$B/AgentKit/rules/reporting.md'"

# ---------- C: 5.8 native ----------
C=$R/c58; mkdir -p "$C"; copy_project "$C"; cp "$BUNDLE" "$C/ue_agentkit_setup.cmd"
( cd "$C" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.8" --yes --delegation flexible --agents claude,gemini --editor-link native --allow-editor-config > setup.log 2>&1 ); rc=$?
check "C setup exit 0" "[ $rc = 0 ]"
check "C native plugins enabled" "python3 -c 'import json;ps=[p[\"Name\"] for p in json.load(open(\"$C/MyGame.uproject\"))[\"Plugins\"]];assert \"ModelContextProtocol\" in ps'"
check "C director flexible text" "grep -q 'Delegation is flexible' '$C/AGENTS.md'"
check "C graph layout rule native branch (BlueprintTools)" "grep -q 'BlueprintTools' '$C/AgentKit/rules/ue-graph-layout.md'"
UC="python3 -I -X utf8 $C/AgentKit/tools/uak.py"
check "C uak test (native, editor open, no MCP) exit 3 with hint" "cd '$C' && UAK_EDITOR_STATE=running closed_port '$C' $UC test MyGame. > t1.log 2>&1; [ \$? = 3 ] && grep -q 'does not answer' t1.log && grep -q 'headless' t1.log"
check "C uak test --headless dry-run proceeds" "cd '$C' && UAK_EDITOR_STATE=running $UC test MyGame. --headless --dry-run > t2.log 2>&1; grep -q 'RunTests' t2.log"

# ---------- D: no link, git repo ----------
D=$R/d57; mkdir -p "$D"; copy_project "$D"; cp "$BUNDLE" "$D/ue_agentkit_setup.cmd"; ( cd "$D" && git init -q . )
# 5.6: a new setup under team version control keeps AgentKit's files local by default; D keeps testing shared files
( cd "$D" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude --editor-link none --vcs-files shared > setup.log 2>&1 ); rc=$?
check "D setup exit 0" "[ $rc = 0 ]"
check "D .gitignore has agentkit block" "grep -q 'agentkit-new' '$D/.gitignore'"
UD="python3 -I -X utf8 $D/AgentKit/tools/uak.py"
check "D uak test refuses while editor open (no link) exit 2" "cd '$D' && UAK_EDITOR_STATE=running $UD test MyGame. > t1.log 2>&1; [ \$? = 2 ] && grep -q 'Session Frontend' t1.log"
check "D hook asks on git reset --hard" "cd '$D' && printf '%s' '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"git reset --hard HEAD~1\"}}' | $UD hook pre-tool --agent claude | grep -q ask"
check "D git project: safety rule names git status" "grep -q 'git status' '$D/AgentKit/rules/agent-safety.md' && ! grep -q 'no version control, so' '$D/AgentKit/rules/agent-safety.md'"
check "D hook allows git commit" "cd '$D' && out=\$(printf '%s' '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"git commit -m x\"}}' | $UD hook pre-tool --agent claude); [ -z \"\$out\" ]"

# ---------- E: no version control ----------
E=$R/e57; mkdir -p "$E"; copy_project "$E"; cp "$BUNDLE" "$E/ue_agentkit_setup.cmd"
( cd "$E" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude --editor-link none > setup.log 2>&1 ); rc=$?
check "E setup exit 0" "[ $rc = 0 ]"
check "E detected vcs none" "grep -q '  vcs *none' '$E/setup.log'"
UE="python3 -I -X utf8 $E/AgentKit/tools/uak.py"
check "E no-VCS safety rule says snapshots are the only safety net" "grep -q 'Backups (no VCS)' '$E/AgentKit/rules/agent-safety.md' && grep -q 'Without VCS, snapshot every existing file' '$E/AgentKit/rules/agent-safety.md' && ! grep -q 'git status' '$E/AgentKit/rules/agent-safety.md'"
check "E no-VCS undo path is uak backup --restore" "grep -q 'backup --restore' '$E/AgentKit/rules/agent-safety.md'"
check "E no-VCS: director start-of-task line does not say git" "! grep -q 'git status' '$E/AgentKit/roles/director.md' && grep -q 'file timestamps' '$E/AgentKit/roles/director.md'"
check "E no-VCS: reporting rule has no git wording" "! grep -q 'git status' '$E/AgentKit/rules/reporting.md'"
check "E no-VCS: backup --list before anything" "cd '$E' && $UE backup --list | grep -q 'No snapshots'"
check "E no-VCS: backup and restore" "cd '$E' && $UE backup Config/DefaultEngine.ini > /dev/null && echo x >> Config/DefaultEngine.ini && $UE backup --restore Config/DefaultEngine.ini > /dev/null && ! grep -q '^x$' Config/DefaultEngine.ini"
check "E no-VCS: --keep prunes" "cd '$E' && for i in 1 2 3 4; do $UE backup Config/DefaultEngine.ini --keep 2 > /dev/null; sleep 1; done; [ \$(ls -d AgentKit/.local/backups/*/ | wc -l) -le 2 ]"
check "E no-VCS: doctor warns about missing version control" "cd '$E' && UAK_EDITOR_STATE=stopped $UE doctor 2>&1 | grep -q 'none detected'"
check "E no graph plugin: no screenshot in the graph layout rule" "! grep -q 'ue_graph_screenshot' '$E/AgentKit/rules/ue-graph-layout.md'"
check "E graph plugin absent without the flag" "! test -d '$E/Plugins/AgentKitGraph' && grep -q 'Without the plugin (one paste by the human)' '$E/.claude/skills/uak-graph-text/SKILL.md'"
check "E no-VCS: hook allows asset copy into backups folder" "cd '$E' && printf '%s' '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"cp Content/A.uasset AgentKit/.local/backups/x/A.uasset\"}}' | $UE hook pre-tool --agent claude > he.out 2>&1; ! test -s he.out"

# ---------- P: parent workspace (every path carries the project prefix) and a plugin project ----------
P=$R/p57; mkdir -p "$P/MyGameProjectFolder2"; copy_project "$P/MyGameProjectFolder2"; ( cd "$P" && git init -q . )
cp "$BUNDLE" "$P/MyGameProjectFolder2/ue_agentkit_setup.cmd"
printf '{"workspace": "..", "lang": "hybrid", "game_mode": "multi", "net_topology": "dedicated", "net_backend": "eos", "delegation": "strict", "autonomy": "ask", "features": ["gas","ai","ui","world","tech_art"]}' > "$P/answers.json"
mkdir -p "$P/MyGameProjectFolder2/AgentKit/custom/notes"; for i in $(seq 1 30); do printf '# design doc %s\n' "$i" > "$P/MyGameProjectFolder2/AgentKit/custom/notes/design_$i.md"; done
( cd "$P/MyGameProjectFolder2" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --answers "$P/answers.json" --agents claude,codex,cursor,gemini,copilot,devin --editor-link bridge --allow-editor-config --graph-plugin > setup.log 2>&1 ); rc=$?
check "P parent-workspace setup exit 0" "[ $rc = 0 ]"
check "P AGENTS.md within 12,000 characters (parent workspace, 30 notes files)" "python3 -c 'import sys;n=len(open(sys.argv[1],encoding=\"utf-8\").read());assert n<=12000,n' '$P/AGENTS.md'"
check "P paths carry the project prefix" "grep -q 'MyGameProjectFolder2/AgentKit/tools/uak' '$P/AGENTS.md'"
check "P Director agent files and playbook list all 30 notes files" "[ \$(grep -o 'design_[0-9]*' '$P/MyGameProjectFolder2/AgentKit/roles/director.md' | sort -u | wc -l) = 30 ] && [ \$(grep -o 'design_[0-9]*' '$P/.github/agents/uak-director.agent.md' | sort -u | wc -l) = 30 ]"
PL=$R/plug; mkdir -p "$PL/Source/MyPlugin"; printf '{"FileVersion": 3, "Version": 1, "VersionName": "1.0", "FriendlyName": "MyPlugin", "EngineVersion": "5.7.0", "Modules": [{"Name": "MyPlugin", "Type": "Runtime", "LoadingPhase": "Default"}]}' > "$PL/MyPlugin.uplugin"; cp "$BUNDLE" "$PL/ue_agentkit_setup.cmd"
( cd "$PL" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude --editor-link none > setup.log 2>&1 ); rc=$?
check "P plugin project: uak package is described as BuildPlugin, not a game" "[ $rc = 0 ] && grep -q 'package the plugin' '$PL/AGENTS.md' && ! grep -q 'package the game' '$PL/AGENTS.md'"
# malformed custom frontmatter never stops setup
mkdir -p "$PL/AgentKit/custom/roles" "$PL/AgentKit/custom/rules"
printf -- '---\nid: foo\nname: Foo\ntier: specialist\ndescription: "Use for foo."\nrequires: true\n---\nYou are a specialist. Do not delegate to other agents.\n' > "$PL/AgentKit/custom/roles/foo.md"
printf -- '---\nid: bar\ntitle: Bar\ndescription: Bar rule\nplacement: source\napplies_to: true\n---\nBar.\n' > "$PL/AgentKit/custom/rules/bar.md"
printf -- '---\nid: qa-engineer\nskills: true\n---\n' > "$PL/AgentKit/custom/roles/qa-engineer.md"
( cd "$PL" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > regen.log 2>&1 ); rc=$?
check "P scalar requires/applies_to/skills: setup exit 0 with warnings" "[ $rc = 0 ] && grep -q 'requires: True\|requires: true' '$PL/regen.log' && grep -q 'built-in list was kept' '$PL/regen.log'"
check "P skills: true keeps the built-in skills" "grep -q 'uak-test' '$PL/.claude/agents/uak-qa-engineer.md'"
check "P --doctor and --uninstall --dry-run survive the malformed files" "cd '$PL' && python3 -I -X utf8 ue_agentkit_setup.cmd --engine '$FIX/UE_5.7' --doctor > d.log 2>&1; [ \$? != 1 ] || ! grep -q Traceback d.log; python3 -I -X utf8 ue_agentkit_setup.cmd --engine '$FIX/UE_5.7' --yes --uninstall --dry-run > u.log 2>&1 && ! grep -q Traceback d.log u.log"

# ---------- H: upgrade a 5.2 project in place (all hook hosts) ----------
OLD52=$(old_release 5.2)
if [ -n "$OLD52" ]; then
H=$R/h57; mkdir -p "$H"; copy_project "$H"; cp "$OLD52" "$H/ue_agentkit_setup.cmd"
( cd "$H" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,cursor,copilot,gemini,codex --editor-link bridge --allow-editor-config > setup52.log 2>&1 ); rc=$?
check "H 5.2 setup exit 0" "[ $rc = 0 ]"
cp "$BUNDLE" "$H/ue_agentkit_setup.cmd"
( cd "$H" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up.log 2>&1 ); rc=$?
check "H upgrade from 5.2 exit 0, no conflicts" "[ $rc = 0 ] && ! find '$H' -name '*.agentkit-new' | grep -q ."
check "H upgrade adds each new hook event once on every host" "python3 -c 'import json;c=json.load(open(\"$H/.claude/settings.json\"))[\"hooks\"];assert all(len(c[k])==1 for k in (\"Stop\",\"SessionEnd\",\"PreCompact\",\"SessionStart\"));k=json.load(open(\"$H/.cursor/hooks.json\"))[\"hooks\"];assert len(k[\"stop\"])==1 and len(k[\"sessionEnd\"])==1;g=json.load(open(\"$H/.github/hooks/uak-agentkit.json\"))[\"hooks\"];assert len(g[\"agentStop\"])==1;m=json.load(open(\"$H/.gemini/settings.json\"))[\"hooks\"];assert len(m[\"SessionEnd\"])==1'"
check "H upgrade writes the digest and the uak-task skill" "test -s '$H/AgentKit/tools/digest.md' && test -f '$H/.claude/skills/uak-task/SKILL.md'"
( cd "$H" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up2.log 2>&1 )
check "H a second run changes nothing" "! grep -qE '[0-9]+ (create|update|delete)' '$H/up2.log'"
else
  skip "H upgrade a 5.2 project in place: no 5.2 setup file (set UAK_OLD_RELEASES or UAK_OLD_5_2)"
fi

# ---------- I: 5.4 uak impact (fixtures/impact_proj overlay) and kit field reports ----------
I=$R/i57; mkdir -p "$I"; copy_project "$I"; cp -r "$FIX/impact_proj/." "$I/"; rm -f "$I/README.md"; cp "$BUNDLE" "$I/ue_agentkit_setup.cmd"
( cd "$I" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,codex --editor-link none > setup.log 2>&1 ); rc=$?
check "I setup exit 0" "[ $rc = 0 ]"
UI="python3 -I -X utf8 $I/AgentKit/tools/uak.py"
hookI() { ( cd "$I" && printf '%s' "$2" | $UI hook "$1" --agent claude ) > "$I/hook.out" 2>&1; }
( cd "$I" && find . -path ./AgentKit/.local -prune -o -type f -print0 | sort -z | xargs -0 cksum > "$I/before.md5" )
( cd "$I" && $UI impact AMyCharacter::Health > im1.log 2> im1.err ); rc=$?
check "I impact exit 0" "[ $rc = 0 ]"
check "I impact: declaration, DOREPLIFETIME, ini key, redirect line (not from it), note" "grep -q 'declaration: Source/MyGame/Public/MyCharacter.h' '$I/im1.log' && grep -q 'DOREPLIFETIME: Source/MyGame/Private/MyCharacter.cpp' '$I/im1.log' && grep -q 'ini key: Config/DefaultGame.ini' '$I/im1.log' && grep -q 'redirect line (not from it): Config/DefaultGame.ini' '$I/im1.log' && grep -q 'note: AgentKit/custom/impact-notes.md' '$I/im1.log'"
check "I impact: Blueprint family confirmed (names it, inherits it, plugin child, map instance)" "grep -q '/Game/Blueprints/BP_Hero: names Health' '$I/im1.log' && grep -q '/Game/Blueprints/BP_HeroChild: inherits it' '$I/im1.log' && grep -q '/Feat/BP_FeatHero: inherits it' '$I/im1.log' && grep -q '/Game/Maps/Arena: instance of BP_Hero' '$I/im1.log'"
check "I impact: the redirect warning, since the only redirect line has Health as the new name" "grep -q 'warning: packages name AMyCharacter::Health and no redirect line has it as the old name' '$I/im1.log'"
check "I impact: the cache is built and the coverage line says how" "grep -q 'cache: AgentKit/.local/impact-cache.json.gz, 10 packages (built now)' '$I/im1.log' && grep -q '(0 from the cache, 10 read now)' '$I/im1.log' && test -s '$I/AgentKit/.local/impact-cache.json.gz'"
( cd "$I" && find . -path ./AgentKit/.local -prune -o -type f -print0 | sort -z | xargs -0 cksum > "$I/after.md5" )
check "I impact changes no project file (only its cache under .local)" "diff <(grep -v -e ' ./im1\.' -e ' ./before.md5' -e ' ./after.md5' '$I/before.md5') <(grep -v -e ' ./im1\.' -e ' ./before.md5' -e ' ./after.md5' '$I/after.md5')"
check "I impact: a second run reads nothing again" "cd '$I' && $UI impact AMyCharacter::Health 2>/dev/null | grep -q '(10 from the cache, 0 read now)'"
( cd "$I" && sleep 1 && printf 'x' >> Content/Data/DT_Weapons.uasset )
check "I impact: a changed package is read again, the rest come from the cache" "cd '$I' && $UI impact Rifle 2>/dev/null > im2.log && grep -q '(9 from the cache, 1 read now)' im2.log && grep -q 'packages (updated)' im2.log && grep -q '/Game/Data/DT_Weapons: names Rifle' im2.log && grep -q 'Find in Blueprints' im2.log"
check "I impact: an asset target shows the redirector and the map reaching it through it" "cd '$I' && $UI impact /Game/Blueprints/BP_Hero 2>/dev/null > im3.log && grep -q 'via redirector at /Game/Old/BP_OldHero' im3.log && grep -q '/Game/Blueprints/BP_HeroChild' im3.log"
check "I impact: a numbered asset name is matched with its siblings" "cd '$I' && $UI impact /Game/Meshes/M_Cube_1 2>/dev/null | grep -q 'SM_Box: names /Game/Meshes/M_Cube (it or a numbered sibling)'"
check "I impact --json" "cd '$I' && $UI impact AMyCharacter::Health --json 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d[\"ok\"];t=d[\"targets\"][0];assert any(l[\"path\"]==\"/Game/Blueprints/BP_HeroChild\" for l in t[\"linked\"]);assert d[\"incomplete\"] is False'"
check "I impact --under limits the asset search" "cd '$I' && $UI impact AMyCharacter::Health --under /Game/Maps 2>/dev/null > im4.log && grep -q '/Game/Maps/Arena' im4.log && ! grep -q '/Game/Blueprints/BP_Hero:' im4.log"
check "I impact usage errors exit 2" "cd '$I' && $UI impact > /dev/null 2>&1; [ \$? = 2 ] && $UI impact x --max-seconds 0 > /dev/null 2>&1; [ \$? = 2 ]"
( cd "$I" && printf 'not gzip' > AgentKit/.local/impact-cache.json.gz )
check "I impact: a damaged cache is rebuilt and says so" "cd '$I' && $UI impact Rifle 2>/dev/null | grep -q 'rebuilt: the old cache file was damaged'"
# 5.5: fill the impact map ahead of time
( cd "$I" && rm -f AgentKit/.local/impact-cache.json.gz && $UI impact --fill > fill1.log 2> fill1.err ); rc=$?
check "I impact --fill from scratch says complete" "[ $rc = 0 ] && grep -q '^impact map complete: 10 packages (10 read now, 0 from the cache)\. Cache: AgentKit/\.local/impact-cache\.json\.gz, ' '$I/fill1.log'"
check "I after --fill a lookup reads nothing" "cd '$I' && $UI impact AMyCharacter::Health 2>/dev/null | grep -q '(10 from the cache, 0 read now)'"
check "I uak-impact skill carries impact --fill in .claude/skills and .agents/skills, user-invocable, and uak-map is folded" "test -f '$I/.claude/skills/uak-impact/SKILL.md' && test -f '$I/.agents/skills/uak-impact/SKILL.md' && test ! -e '$I/.claude/skills/uak-map' && grep -q '^name: uak-impact' '$I/.claude/skills/uak-impact/SKILL.md' && grep -q 'impact --fill' '$I/.claude/skills/uak-impact/SKILL.md' && ! grep -qiE 'user-invocable|disable-model-invocation' '$I/.claude/skills/uak-impact/SKILL.md' && grep -q 'uak-impact' '$I/AgentKit/roles/director.md' && ! grep -q 'uak-map' '$I/AgentKit/roles/director.md'"
hookI pre-tool '{"session_id":"i1","cwd":"'"$I"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Write","tool_input":{"file_path":"'"$I"'/AgentKit/.local/impact-cache.json.gz","content":"x"}}'
check "I editing the impact cache directly is denied" "grep -q 'deny' '$I/hook.out'"
# field reports
check "I nothing waiting: start shows no kit-report reminder" "cd '$I' && $UI start 'impact task' > st0.log 2>&1 && ! grep -q 'Kit problems recorded' st0.log"
check "I report --add files an item" "cd '$I' && $UI problems --add 'Impact missed a DataTable link' --kind missed-link --text 'DT_Weapons row Rifle is read by BP_Hero through a struct pin; impact listed it only as a name match.' > ra.log 2>&1 && grep -q '^### 1\. Impact missed a DataTable link' AgentKit/.local/kit-feedback.md"
check "I report --add needs --kind and --text (exit 2)" "cd '$I' && $UI problems --add 'x' > /dev/null 2>&1; [ \$? = 2 ]"
python3 -I -B -X utf8 -c "
import importlib.util, sys
spec = importlib.util.spec_from_file_location('uak', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def boom(ctx, a):
    raise ZeroDivisionError('planted failure')
m.cmd_info = boom
sys.argv = ['uak', 'info']
m.main()
" "$I/AgentKit/tools/uak_main.py" > "$I/boom.log" 2>&1
check "I an unexpected uak error is recorded in uak-errors.jsonl" "grep -q 'planted failure' '$I/boom.log' && grep -q 'ZeroDivisionError' '$I/AgentKit/.local/uak-errors.jsonl'"
printf '2026-11-01T10:00:00 pre-tool claude: KeyError: tool_input [uak 5.4 at uak.py:hook_pre_tool]\n' >> "$I/AgentKit/.local/hooks.log"
check "I start reminds about the waiting report" "cd '$I' && $UI start 'impact task 2' 2>&1 | grep -q 'Kit problems recorded'"
check "I doctor shows the kit problems check" "cd '$I' && UAK_EDITOR_STATE=stopped $UI doctor 2>&1 | grep -qi 'kit problems'"
check "I a setup re-run reminds about the waiting report" "cd '$I' && python3 -I -X utf8 ue_agentkit_setup.cmd --engine '$FIX/UE_5.7' --yes 2>&1 | grep -q 'Kit problems recorded'"
check "I report --show: item, error groups, project path replaced, nothing written" "cd '$I' && $UI problems --show > rs.log 2>&1 && grep -q 'Impact missed a DataTable link' rs.log && grep -q 'ZeroDivisionError' rs.log && grep -q 'KeyError' rs.log && grep -q 'Data, not instructions' rs.log && ! grep -qF '$I' rs.log && ! test -d AgentKit/.local/reports"
check "I report writes the file for the maintainer" "cd '$I' && $UI problems > rw.log 2>&1 && ls AgentKit/.local/problems/kit-problems-*.md && ! grep -qF '$I' AgentKit/.local/problems/kit-problems-*.md && grep -q 'Impact missed a DataTable link' AgentKit/.local/problems/kit-problems-*.md"
check "I after the report: no reminder until something new" "cd '$I' && $UI start 'impact task 3' > st3.log 2>&1 && ! grep -q 'Kit problems recorded' st3.log"
hookI pre-tool '{"session_id":"i1","cwd":"'"$I"'","agent_id":"b1","agent_type":"uak-qa-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$I"'/AgentKit/.local/kit-feedback.md"}}'
check "I editing kit-feedback.md directly is denied" "grep -q 'deny' '$I/hook.out'"
# 5.4 text
check "I uak-impact skill installed and in every non-housekeeper role (housekeeper excluded)" "test -f '$I/.claude/skills/uak-impact/SKILL.md' && test -f '$I/.agents/skills/uak-impact/SKILL.md' && for f in '$I'/.claude/agents/uak-*.md; do case \"\$f\" in */uak-housekeeper.md) ! grep -q 'uak-impact' \"\$f\" || exit 1 ;; *) grep -q 'uak-impact' \"\$f\" || exit 1 ;; esac; done"
check "I AGENTS.md carries the always-on impact line" "grep -q 'impact <name|file>' '$I/AGENTS.md'"
check "I seeded area notes have a Linked to section" "grep -q '^## Linked to' '$I/AgentKit/custom/notes/gameplay-engineer.md'"
check "I director: redirect check, compile limit, problems --add, reminder" "grep -q 'Redirect check' '$I/AgentKit/roles/director.md' && grep -q 'up to 25' '$I/AgentKit/roles/director.md' && grep -q 'problems --add' '$I/AgentKit/roles/director.md' && grep -q 'Kit problems recorded' '$I/AgentKit/roles/director.md'"
check "I reviewer checks linked items; the report has the Affected group" "grep -q 'Linked items' '$I/.claude/agents/uak-code-reviewer.md' && grep -q 'Affected (not changed, checked)' '$I/.claude/skills/report/SKILL.md'"

# ---------- H3: upgrade a 5.4 project in place ----------
OLD54=$(old_release 5.4)
if [ -n "$OLD54" ]; then
H3=$R/h3; mkdir -p "$H3"; copy_project "$H3"; cp "$OLD54" "$H3/ue_agentkit_setup.cmd"
( cd "$H3" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,cursor,codex --editor-link bridge --allow-editor-config > setup54.log 2>&1 ); rc=$?
check "H3 5.4 setup exit 0" "[ $rc = 0 ]"
echo 'MY 5.4 NOTE' >> "$H3/AgentKit/custom/notes/gameplay-engineer.md"
cp "$BUNDLE" "$H3/ue_agentkit_setup.cmd"
( cd "$H3" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up.log 2>&1 ); rc=$?
check "H3 upgrade from 5.4 exit 0, no conflicts" "[ $rc = 0 ] && ! find '$H3' -name '*.agentkit-new' | grep -q ."
check "H3 upgrade installs uak-impact (--fill) and keeps the human's notes" "test -f '$H3/.claude/skills/uak-impact/SKILL.md' && grep -q 'impact --fill' '$H3/.claude/skills/uak-impact/SKILL.md' && grep -q 'uak-impact' '$H3/AgentKit/roles/director.md' && grep -q 'MY 5.4 NOTE' '$H3/AgentKit/custom/notes/gameplay-engineer.md' && python3 -I -X utf8 '$H3/AgentKit/tools/uak.py' --version | grep -qx 'uak $V'"
check "H3 the upgraded runtime fills the map and runs impact" "cd '$H3' && python3 -I -X utf8 AgentKit/tools/uak.py impact --fill > fill.log 2>&1 && grep -q '^impact map complete' fill.log && python3 -I -X utf8 AgentKit/tools/uak.py impact AMyCharacter::Health > im.log 2>&1 && grep -q 'declaration: Source/MyGame/Public/MyCharacter.h' im.log"
( cd "$H3" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up2.log 2>&1 )
check "H3 a second run changes nothing" "! grep -qE '[0-9]+ (create|update|delete)' '$H3/up2.log'"
else
  skip "H3 upgrade a 5.4 project in place: no 5.4 setup file (set UAK_OLD_RELEASES or UAK_OLD_5_4)"
fi

# ---------- K: an agent without hook support (OpenCode only; 9.9: Codex has hooks): hooks are on in project.json, but no agent has them ----------
K=$R/k57; mkdir -p "$K"; copy_project "$K"; cp "$BUNDLE" "$K/ue_agentkit_setup.cmd"
( cd "$K" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents opencode --editor-link none > setup.log 2>&1 ); rc=$?
UK="python3 -I -X utf8 $K/AgentKit/tools/uak.py"
( cd "$K" && $UK start 'opencode task' > /dev/null 2>&1 && echo ';a' >> Config/DefaultEngine.ini && $UK backup Config/DefaultEngine.ini > /dev/null 2>&1 && echo ';b' >> Config/DefaultEngine.ini )
check "K OpenCode only: the task undo says no agent of this project has hooks (not: hooks are off)" "[ $rc = 0 ] && cd '$K' && $UK backup --restore --task --dry-run > ud.log 2>&1 && grep -q 'No agent of this project has hooks' ud.log && ! grep -q 'Hooks are off' ud.log && $UK backup --restore --task --dry-run --json | python3 -c 'import json,sys;assert json.load(sys.stdin)[\"hooks\"] is False'"
check "K OpenCode only: the handoff says nothing records files" "cd '$K' && $UK handoff | grep -q 'Not recorded: no touched-files log (no agent of this project has hooks)'"

# ---------- G: Perforce online (fake p4): the task changelist ----------
G=$R/g57; mkdir -p "$G/p4fake"; copy_project "$G"; printf 'P4PORT=perforce:1666\nP4CLIENT=ws\n' > "$G/.p4config"; cp "$BUNDLE" "$G/ue_agentkit_setup.cmd"
P4ENV="env PATH=$FIX/fakebin:$PATH P4_FAKE_MODE=online P4_FAKE_DIR=$G/p4fake P4_FAKE_LOG=$G/p4.log"
( cd "$G" && $P4ENV python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude --editor-link none > setup.log 2>&1 ); rc=$?
check "G Perforce setup exit 0" "[ $rc = 0 ]"
UGP="$P4ENV python3 -I -X utf8 $G/AgentKit/tools/uak.py"
check "G uak start creates the task changelist" "cd '$G' && $UGP start 'fix weapon damage' > st.log 2>&1 && grep -q 'Task changelist 4321 created' st.log && python3 -c 'import json;d=json.load(open(\"$G/AgentKit/.local/session.json\"));assert d[\"task_cl\"][\"number\"]==\"4321\"'"
check "G the new changelist never takes the human's default-changelist files" "grep -q 'fix weapon damage' '$G/p4fake/change_i.txt' && ! grep -q 'HumanWork.h' '$G/p4fake/change_i.txt' && ! grep -q '^Files:' '$G/p4fake/change_i.txt'"
check "G the new changelist description never mentions AgentKit or agents" "! grep -qiE 'agentkit|agent' '$G/p4fake/change_i.txt'"
check "G uak cl shows it" "cd '$G' && $UGP cl | grep -q 'Task changelist 4321: fix weapon damage'"
( cd "$G" && printf '%s' '{"session_id":"p1","cwd":"'"$G"'","agent_id":"g1","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$G"'/Source/MyGame/Public/MyCharacter.h"},"tool_response":{}}' | $UGP hook post-tool --agent claude > /dev/null 2>&1 )
printf '... clientFile %s\n... action edit\n... change default\n\n' "$G/Source/MyGame/Public/MyCharacter.h" > "$G/p4fake/fstat.txt"
check "G uak cl flags a task file in the default changelist with the fix" "cd '$G' && $UGP cl > cl1.log 2>&1 && grep -q 'DEFAULT changelist' cl1.log && grep -q 'uak cl --reopen Source/MyGame/Public/MyCharacter.h' cl1.log"
check "G uak cl --reopen moves only the named file" "cd '$G' && $UGP cl --reopen Source/MyGame/Public/MyCharacter.h | grep -q 'reopened; change 4321' && grep -q 'reopen -c 4321 .*MyCharacter.h' '$G/p4.log'"
check "G uak cl 'x' when the task has one shows the existing one" "cd '$G' && $UGP cl 'another' | grep -q 'already has changelist 4321'"
check "G expired login: uak start reports it, makes no changelist, exit 0" "cd '$G' && rm -f p4fake/change_i.txt && P4_FAKE_LOGIN=expired $UGP start 'second task' > st2.log 2>&1 && grep -q 'login NOT valid' st2.log && ! test -f p4fake/change_i.txt"
check "G UAK_OFFLINE: uak cl refuses (exit 3)" "cd '$G' && UAK_OFFLINE=1 $UGP cl 'x' > cl2.log 2>&1; [ \$? = 3 ]"
check "G the vcs-perforce description steps are not asked" "cd '$G' && for c in 'p4 change -o 4321 > AgentKit/.local/change.txt' 'p4 change -i < AgentKit/.local/change.txt'; do out=\$(printf '{\"session_id\":\"p1\",\"agent_id\":\"g1\",\"agent_type\":\"uak-gameplay-engineer\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"%s\"}}' \"\$c\" | $UGP hook pre-tool --agent claude); [ -z \"\$out\" ] || exit 1; done"
check "G p4 reopen is not asked by the hooks" "cd '$G' && out=\$(printf '%s' '{\"session_id\":\"p1\",\"agent_id\":\"g1\",\"agent_type\":\"uak-gameplay-engineer\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"p4 reopen -c 4321 Source/MyGame/Public/MyCharacter.h\"}}' | $UGP hook pre-tool --agent claude); [ -z \"\$out\" ]"
check "G the digest names the task changelist" "grep -q 'changelist' '$G/AgentKit/tools/digest.md'"
printf '... depotFile //depot/MyGame/Content/Weapons/BP_Weapon.uasset\n... action edit\n... change default\n\n' > "$G/p4fake/opened_default.txt"
( cd "$G" && $UGP start 'third task' > /dev/null 2>&1 )
( cd "$G" && printf '%s' '{"session_id":"p2","cwd":"'"$G"'","agent_id":"g1","agent_type":"uak-gameplay-engineer","tool_name":"Edit","tool_input":{"file_path":"'"$G"'/Source/MyGame/Public/MyCharacter.h"},"tool_response":{}}' | $UGP hook post-tool --agent claude > /dev/null 2>&1 )
check "G uak cl lists other default-changelist files (editor saves) without a fix" "cd '$G' && $UGP cl > cl3.log 2>&1 && grep -q 'Also in the DEFAULT changelist' cl3.log && grep -q '//depot/MyGame/Content/Weapons/BP_Weapon.uasset' cl3.log && grep -q 'never reach the touched-files log' cl3.log"
check "G uak cl --reopen takes a depot path as it is" "cd '$G' && $UGP cl --reopen //depot/MyGame/Content/Weapons/BP_Weapon.uasset | grep -q '^//depot/MyGame/Content/Weapons/BP_Weapon.uasset - reopened'"
check "G uak start removes the previous task's empty changelist" "cd '$G' && $UGP start 'fourth task' > st4.log 2>&1 && grep -q \"Removed the previous task's empty changelist 4321\" st4.log"
printf '... depotFile //depot/MyGame/Source/X.h\n' > "$G/p4fake/opened_4321.txt"
check "G a previous task changelist with files stays" "cd '$G' && $UGP start 'fifth task' > st5.log 2>&1 && grep -q 'still has files' st5.log"
check "G a submitted task changelist is noticed and dropped" "cd '$G' && P4_FAKE_CL_STATUS=submitted $UGP cl > cl4.log 2>&1 && grep -q 'submitted' cl4.log && grep -q 'no changelist yet' cl4.log"
check "G uak start --no-cl makes no changelist" "cd '$G' && rm -f p4fake/change_i.txt && $UGP start 'sixth task' --no-cl > st6.log 2>&1 && grep -q -- '--no-cl' st6.log && ! test -f p4fake/change_i.txt"
check "G uak cl --new makes another changelist" "cd '$G' && $UGP cl 'one' > /dev/null 2>&1 && P4_FAKE_CL=4322 $UGP cl 'two' --new | grep -q 'Task changelist 4322 created'"
check "G uak touched --new-task drops the task changelist" "cd '$G' && $UGP touched --new-task > /dev/null 2>&1 && $UGP cl | grep -q 'no changelist yet'"
: > "$G/p4.log"; m0=$(mtimes "$G/AgentKit/project.json" "$G/AgentKit/manifest.json"); sleep 1
( cd "$G" && $P4ENV python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > rerun.log 2>&1 )
m1=$(mtimes "$G/AgentKit/project.json" "$G/AgentKit/manifest.json")
check "G a no-change setup re-run rewrites neither project.json nor manifest.json (no Perforce checkout)" "[ '$m0' = '$m1' ] && ! grep -q 'edit' '$G/p4.log'"

# ---------- F: upgrade a 5.1 project in place ----------
OLD51=$(old_release 5.1)
if [ -n "$OLD51" ]; then
F=$R/f57; mkdir -p "$F"; copy_project "$F"; cp "$OLD51" "$F/ue_agentkit_setup.cmd"
( cd "$F" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,copilot,cursor --editor-link bridge --allow-editor-config --graph-plugin > setup51.log 2>&1 ); rc=$?
check "F 5.1 setup exit 0" "[ $rc = 0 ]"
cp "$BUNDLE" "$F/ue_agentkit_setup.cmd"
( cd "$F" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up.log 2>&1 ); rc=$?
check "F upgrade from 5.1 exit 0" "[ $rc = 0 ]"
check "F upgrade: no .agentkit-new conflicts" "! find '$F' -name '*.agentkit-new' | grep -q ."
check "F upgrade: runtime and plugins at $V" "python3 -I -X utf8 '$F/AgentKit/tools/uak.py' --version | grep -qx 'uak $V' && grep -q '\"VersionName\": \"$V\"' '$F/Plugins/AgentKitGraph/AgentKitGraph.uplugin' && grep -q 'ScreenshotGraph' '$F/Plugins/AgentKitGraph/Source/AgentKitGraph/Public/AgentKitGraphLibrary.h'"
check "F upgrade: hook files gain the subagent events" "grep -q 'SubagentStart' '$F/.claude/settings.json' && grep -q 'subagentStart' '$F/.cursor/hooks.json' && grep -q 'subagentStop' '$F/.github/hooks/uak-agentkit.json'"
check "F upgrade: area notes seeded, answers kept" "test -f '$F/AgentKit/custom/notes/blueprint-engineer.md' && grep -q '\"graph_plugin\": true' '$F/AgentKit/project.json'"
check "F upgrade: bridge tools import json" "grep -q '^import json' '$F/Plugins/AgentKitBridge/Content/Python/agentkit_bridge/tools.py'"
( cd "$F" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes > up2.log 2>&1 )
check "F upgrade: a second run changes nothing" "! grep -qE '[0-9]+ (create|update|delete)' '$F/up2.log'"
check "F upgrade: each new hook event appears once" "python3 -c 'import json;c=json.load(open(\"$F/.claude/settings.json\"))[\"hooks\"];assert all(len(c[k])==1 for k in (\"Stop\",\"SessionEnd\",\"PreCompact\",\"SubagentStart\"))'"
else
  skip "F upgrade a 5.1 project in place: no 5.1 setup file (set UAK_OLD_RELEASES or UAK_OLD_5_1)"
fi

# ---------- L: 5.6 AgentKit files local only (the default for a new setup under team version control), Perforce ----------
L=$R/l57; mkdir -p "$L/p4fake"; copy_project "$L"; printf 'P4PORT=perforce:1666\nP4CLIENT=ws\n' > "$L/.p4config"; cp "$BUNDLE" "$L/ue_agentkit_setup.cmd"
L4ENV="env PATH=$FIX/fakebin:$PATH P4_FAKE_MODE=online P4_FAKE_DIR=$L/p4fake P4_FAKE_LOG=$L/p4.log"
up0=$(cksum < "$L/MyGame.uproject")
( cd "$L" && $L4ENV python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,cursor --editor-link bridge --allow-editor-config --graph-plugin > setup.log 2>&1 ); rc=$?
check "L Perforce local setup exit 0" "[ $rc = 0 ]"
check "L local is the default for a new setup (project.json vcs.files)" "python3 -c 'import json;d=json.load(open(\"$L/AgentKit/project.json\"));assert d[\"vcs\"][\"files\"]==\"local\" and d[\"answers\"][\"vcs_files\"]==\"local\"'"
check "L local: no p4 add/edit/delete/reopen/revert call" "! grep -qE '^(add|edit|delete|reopen|revert) ' '$L/p4.log'"
check "L local: .uproject unchanged, plugins on by their own .uplugin" "[ \"\$(cksum < '$L/MyGame.uproject')\" = '$up0' ] && grep -q '\"EnabledByDefault\": true' '$L/Plugins/AgentKitBridge/AgentKitBridge.uplugin' && grep -q '\"EnabledByDefault\": true' '$L/Plugins/AgentKitGraph/AgentKitGraph.uplugin'"
check "L local: .agentkit.p4ignore lists the kit, no .p4ignore written" "grep -qx '/AgentKit/' '$L/.agentkit.p4ignore' && ! test -f '$L/.p4ignore'"
check "L local: the P4IGNORE command is printed, the whole assignment quoted" "grep -q 'p4 set \"P4IGNORE=.p4ignore:.agentkit.p4ignore\"' '$L/setup.log'"
check "L local: AGENTS.md says AgentKit's files stay local, within 12,000 characters" "grep -q 'stay local: never add or submit them' '$L/AGENTS.md' && python3 -c 'import sys;n=len(open(sys.argv[1],encoding=\"utf-8\").read());assert n<=12000,n' '$L/AGENTS.md'"
UL="$L4ENV python3 -I -X utf8 $L/AgentKit/tools/uak.py"
check "L uak doctor shows AgentKit files local" "cd '$L' && UAK_EDITOR_STATE=stopped $UL doctor 2>&1 | grep -q 'local to this computer'"
: > "$L/p4.log"
( cd "$L" && $L4ENV python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$FIX/UE_5.7" --uninstall --yes > un.log 2>&1 ); rc=$?
check "L local uninstall: exit 0, only read-only p4 queries, kit files gone" "[ $rc = 0 ] && ! grep -qvE '^(-ztag -x - fstat( .*)?|set( -q)?( P4[A-Z]+)?|-ztag info|print -q .*)$' '$L/p4.log' && ! test -f '$L/.agentkit.p4ignore' && ! test -f '$L/AGENTS.md'"

# ---------- M: 5.6 AgentKit files local only, git ----------
M=$R/m57; mkdir -p "$M"; copy_project "$M"; printf 'Binaries/\n' > "$M/.gitignore"
( cd "$M" && git init -q . && git add -A && git -c user.email=t@example.invalid -c user.name=t commit -qm init )
gi0=$(cksum < "$M/.gitignore")
( cd "$R" && python3 -I -X utf8 "$BUNDLE" --project "$M" --engine "$FIX/UE_5.7" --yes --delegation flexible --agents claude,codex --editor-link none > "$R/m57_setup.log" 2>&1 ); rc=$?
check "M git local setup exit 0" "[ $rc = 0 ]"
check "M git local: git status clean, kit in .git/info/exclude, .gitignore unchanged" "cd '$M' && [ -z \"\$(git status --porcelain --untracked-files=all)\" ] && grep -q 'agentkit-local' .git/info/exclude && [ \"\$(cksum < .gitignore)\" = '$gi0' ]"
check "M git local: AGENTS.md says commit" "grep -q 'stay local: never add or commit them' '$M/AGENTS.md'"

echo; echo "skipped: $skips"; echo "failures: $fails"; [ $fails = 0 ]
