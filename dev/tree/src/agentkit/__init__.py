"""UE AgentKit: agent-agnostic, hierarchical agent scaffolding for Unreal Engine projects."""

# Versioning rule (content/kit/MAINTAINING.md): a version is read as a decimal number and every shipped change gets
# the next one (7.0, 7.1 ... 7.9, 7.91, 7.92 ... 7.99, 7.991: never 7.10, which reads as 7.1); a major bump is the owner's
# decision and the bundler refuses it without --owner-approved-major.
VERSION = "10.49"
SCHEMA_VERSION = 1
# The newest Unreal Engine (major, minor) this kit was checked against; the same value as CHECKED_ENGINE in
# content/runtime/uak.py. Setup accepts a newer engine and says plainly how far its editor-link text was checked.
CHECKED_ENGINE = (5, 8)
# The newest engine whose editor link the kit's text describes from Epic's documentation alone (UE 5.9: the preview
# pages on Unreal MCP, read 2026-11; nothing was tried in a 5.9 editor). The same value as in uak.py.
DOCS_ENGINE = (5, 9)


def newer_engine_text(major, minor, link="native"):
    """What it means that a project's engine is newer than CHECKED_ENGINE, in plain words (setup notes, --doctor).
    link: the project's editor link ("native", "bridge" or "none"); the part on Epic's MCP server is only for a
    project that uses it."""
    checked = "%d.%d" % CHECKED_ENGINE
    head = ("Unreal Engine %d.%d is newer than the engines this AgentKit was checked against (up to Unreal Engine %s; "
            "AgentKit's own version, %s, is not an engine version). Look for a newer AgentKit. Until then: not "
            "affected are setup and builds with the editor closed. " % (major, minor, checked, VERSION))
    if link == "bridge":
        return head + ("Live Coding, tests in the open editor and `uak py --live` go through AgentKitBridge, the "
                       "kit's own editor plugin, and were not tried on %d.%d. This project does not use Epic's MCP "
                       "server as its editor link, so what Epic changed there does not touch your agents' "
                       "instructions." % (major, minor))
    if link != "native":
        return head + ("This project has no editor link, so no command of it goes through one, and what Epic "
                       "changed in its MCP server does not touch your agents' instructions.")
    return head + ("Live Coding, tests in the open editor and `uak py --live` go through the editor link and were "
                   "not tried on %d.%d. What AgentKit tells agents about the editor "
                   "link (how its MCP server starts, the names of its tools, Python in the editor) was checked on "
                   "Unreal Engine %s only. %s. Check such steps in the editor before you rely on them."
                   % (major, minor, checked, docs_engine_text(major, minor)))


def docs_engine_text(major, minor):
    """How far the editor-link text can be trusted on an engine newer than CHECKED_ENGINE."""
    docs = "%d.%d" % DOCS_ENGINE
    if (major, minor) == DOCS_ENGINE:
        return ("For %s it follows Epic's documentation of the %s preview, was not tried in a %s editor, and may be "
                "wrong there" % (docs, docs, docs))
    return ("For %d.%d it describes Unreal Engine %s as Epic documented its preview, and may be wrong on %d.%d"
            % (major, minor, docs, major, minor))
