"""Desired-state output types produced by the generator and consumed by the writer.

All paths are posix paths relative to the workspace root (where agents are opened).
"""

import json


class Out(object):
    kind = "?"

    def __init__(self, path, owner):
        self.path = path.replace("\\", "/")
        self.owner = owner

    def key(self):
        return (self.kind, self.path)


class FileOut(Out):
    """A whole file we own. seed=True: created once if missing, then belongs to the user (never updated/removed)."""
    kind = "file"

    def __init__(self, path, content, owner, newline="\n", seed=False):
        Out.__init__(self, path, owner)
        self.content = content
        self.newline = newline
        self.seed = seed

    def key(self):
        return ("file", self.path)

    def same(self, other):
        return self.content == other.content and self.seed == other.seed


class BlockOut(Out):
    """A managed block inside a file that may also hold user content."""
    kind = "block"

    def __init__(self, path, block_id, content, owner, style="md", position="bottom", create_prefix="",
                 create_suffix="", guard=None):
        Out.__init__(self, path, owner)
        self.block_id = block_id
        self.content = content
        self.style = style              # md | hash
        self.position = position        # top | bottom (only used when the block is first inserted)
        self.create_prefix = create_prefix
        self.create_suffix = create_suffix
        # text that must not already appear outside our blocks (e.g. "[mcp_servers.unreal-mcp]"): if it does, the
        # user defined it themselves and the block is skipped instead of creating a duplicate
        self.guard = guard

    def key(self):
        return ("block", self.path, self.block_id)

    def same(self, other):
        return self.content == other.content and self.style == other.style


class JsonOut(Out):
    """Set obj[key[0]][key[1]]... = value inside a JSON file (other keys untouched)."""
    kind = "json"

    def __init__(self, path, key, value, owner):
        Out.__init__(self, path, owner)
        self.json_key = list(key)
        self.value = value

    def key(self):
        return ("json", self.path, tuple(self.json_key))

    def same(self, other):
        return json.dumps(self.value, sort_keys=True) == json.dumps(other.value, sort_keys=True)


class JsonListOut(Out):
    """Ensure items are present in a JSON list (we only ever remove items we added)."""
    kind = "jsonlist"

    def __init__(self, path, key, items, owner):
        Out.__init__(self, path, owner)
        self.json_key = list(key)
        self.items = list(items)

    def key(self):
        return ("jsonlist", self.path, tuple(self.json_key))

    def same(self, other):
        return self.items == other.items


class IniOut(Out):
    """Set Key=Value in [Section] of an Unreal ini file (previous value restored on removal)."""
    kind = "ini"

    def __init__(self, path, section, ini_key, value, owner):
        Out.__init__(self, path, owner)
        self.section = section
        self.ini_key = ini_key
        self.value = str(value)

    def key(self):
        return ("ini", self.path, self.section, self.ini_key)

    def same(self, other):
        return self.value == other.value


class UpluginOut(Out):
    """Enable a plugin in the .uproject Plugins list (previous entry restored on removal).

    `extra` fields (e.g. {"TargetAllowList": ["Editor"]}) are only used when the entry is new."""
    kind = "uplugin"

    def __init__(self, path, name, owner, extra=None):
        Out.__init__(self, path, owner)
        self.name = name
        self.extra = extra or {}

    def key(self):
        return ("uplugin", self.path, self.name)

    def same(self, other):
        return True


def dedupe(outputs):
    """Merge identical outputs from several adapters; raise on conflicting duplicates."""
    seen = {}
    result = []
    for out in outputs:
        k = out.key()
        if k in seen:
            prev = seen[k]
            if not prev.same(out):
                if isinstance(out, JsonListOut):
                    for item in out.items:
                        if item not in prev.items:
                            prev.items.append(item)
                    if out.owner not in prev.owner.split(","):
                        prev.owner = prev.owner + "," + out.owner
                    continue
                raise ValueError("conflicting outputs for %r (owners %s, %s)" % (k, prev.owner, out.owner))
            if out.owner not in prev.owner.split(","):
                prev.owner = prev.owner + "," + out.owner
            continue
        seen[k] = out
        result.append(out)
    return result
