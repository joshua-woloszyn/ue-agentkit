"""Format-preserving edits: managed blocks, JSON keys, Unreal ini sections, .uproject plugin lists."""

import json
import re
from collections import OrderedDict

from agentkit import util

# --------------------------------------------------------------------------- managed blocks

MD_NOTE = "managed by UE AgentKit: edit outside this block or in AgentKit/custom/, then re-run setup"


# an id must be followed by whitespace, "-->" or the end of the line, so "agentkit" never matches "agentkit-personal"
def _begin_pat(style, block_id):
    if style == "md":
        return r"<!-- agentkit:begin %s(?=[ \t\n]|-->|$)" % re.escape(block_id)
    return r"# >>> agentkit:begin %s(?=[ \t\n]|$)" % re.escape(block_id)


def _end_pat(style, block_id):
    if style == "md":
        return r"<!-- agentkit:end %s -->" % re.escape(block_id)
    return r"# <<< agentkit:end %s(?=[ \t]*(?:\n|$))" % re.escape(block_id)


def _block_re(style, block_id):
    begin, end = _begin_pat(style, block_id), _end_pat(style, block_id)
    if style == "md":
        return re.compile(r"[ \t]*%s[^\n]*-->\n?(.*?)%s[ \t]*\n?" % (begin, end), re.S)
    return re.compile(r"[ \t]*%s[^\n]*\n(.*?)%s[ \t]*\n?" % (begin, end), re.S)


def block_damage(text, style, block_id):
    """None if the block's markers are intact (absent, or one begin followed by one end), else what is wrong.

    A damaged block must not be edited: a lone begin marker would pair with the end marker of a block appended
    later, and replacing that span would delete the user's lines in between."""
    text = util.norm_text(text)
    begins = [m.start() for m in re.finditer(_begin_pat(style, block_id), text)]
    ends = [m.start() for m in re.finditer(_end_pat(style, block_id), text)]
    if not begins and not ends:
        return None
    if len(begins) == 1 and len(ends) == 1 and begins[0] < ends[0]:
        return None
    if not ends:
        return "a begin marker without an end marker" if len(begins) == 1 else "%d begin markers, no end marker" % len(begins)
    if not begins:
        return "an end marker without a begin marker" if len(ends) == 1 else "%d end markers, no begin marker" % len(ends)
    if len(begins) > 1 or len(ends) > 1:
        return "%d begin and %d end markers (expected one of each)" % (len(begins), len(ends))
    return "the end marker comes before the begin marker"


def marker_lines(style, block_id):
    """The exact (begin, end) marker lines we write, for repair hints."""
    lines = render_block(style, block_id, "").split("\n")
    return lines[0], lines[-2]


def render_block(style, block_id, content):
    content = content.rstrip("\n") + "\n"
    if style == "md":
        return "<!-- agentkit:begin %s (%s) -->\n%s<!-- agentkit:end %s -->\n" % (block_id, MD_NOTE, content, block_id)
    return "# >>> agentkit:begin %s (managed by UE AgentKit; re-run setup to change)\n%s# <<< agentkit:end %s\n" % (
        block_id, content, block_id)


def find_block(text, style, block_id):
    m = _block_re(style, block_id).search(util.norm_text(text))
    return m.group(1) if m else None


def set_block(text, style, block_id, content, position="bottom"):
    text = util.norm_text(text)
    block = render_block(style, block_id, content)
    rx = _block_re(style, block_id)
    if rx.search(text):
        return rx.sub(lambda _m: block, text, count=1)
    if not text.strip():
        return block
    if position == "top":
        return block + "\n" + text.lstrip("\n")
    return text.rstrip("\n") + "\n\n" + block


def remove_block(text, style, block_id):
    text = util.norm_text(text)
    out, n = _block_re(style, block_id).subn("", text, count=1)
    if not n:
        return text                 # not there: leave the user's spacing alone
    if not out.strip():
        return ""
    return re.sub(r"\n{3,}", "\n\n", out).strip("\n") + "\n"


def has_marker_outside(text, needle, style, block_ids):
    """True if `needle` appears in text outside our managed blocks (e.g. a duplicate TOML table).

    Comment lines are ignored, and spaces/quotes do not matter (`[mcp_servers."unreal-mcp"]` matches too)."""
    text = util.norm_text(text)
    for bid in block_ids:
        text = _block_re(style, bid).sub("", text)

    def squash(s):
        return re.sub(r"[\s\"']", "", s)
    for line in text.split("\n"):
        if line.lstrip().startswith("#") and not needle.lstrip().startswith("#"):
            continue
        if needle in line or (squash(needle) and squash(line) == squash(needle)):
            return True
    # a TOML table can also be defined without its header line: `unreal-mcp = { ... }` under [mcp_servers], dotted
    # keys (`mcp_servers.unreal-mcp.command = ...`) or an inline parent table; a header of ours would then be invalid
    m = re.match(r"^\[([^\[\]]+)\]$", needle.strip())
    table = toml_key(m.group(1)) if m and style == "hash" else None
    return bool(table) and toml_defines(text, table)


def strip_blocks(text, style, block_ids):
    """`text` without our managed blocks (what the user wrote)."""
    text = util.norm_text(text)
    for bid in block_ids:
        text = _block_re(style, bid).sub("", text)
    return text


def guard_found(text, guard, style, block_ids):
    """True if a BlockOut guard is already defined outside our managed blocks. A string guard is text (see
    has_marker_outside); {"yaml_key": "<key>"} is a top-level key of a YAML mapping, in any form."""
    if isinstance(guard, dict):
        key = guard.get("yaml_key")
        return bool(key) and yaml_top_key(strip_blocks(text, style, block_ids), key)[0]
    return has_marker_outside(text, guard, style, block_ids)


# --------------------------------------------------------------------------- YAML (top-level keys only)

def _yaml_split(text, stop):
    """Pieces of `text` split at `stop` characters outside quotes."""
    out, buf, quote = [], [], None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == stop:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return out


def _yaml_strip_comment(value):
    """A plain YAML value without its trailing ` # comment` (a "#" inside quotes or a word is not a comment)."""
    quote = None
    for i, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or value[i - 1] in " \t"):
            return value[:i].rstrip()
    return value.rstrip()


def yaml_unquote(item):
    item = item.strip()
    if len(item) >= 2 and item[0] == item[-1] and item[0] in "\"'":
        return item[1:-1]
    return item


def yaml_top_key(text, key):
    """(found, items) for a top-level `key:` of a YAML mapping: a scalar (`key: a`), a one-line flow list
    (`key: [a, b]`) or a block list (`key:` then `- a` lines, indented or not). items keeps each value as written
    (quotes included; compare with yaml_unquote); it is None when the value has another form (multi-line flow list,
    block scalar, anchor, mapping). Only column-0 keys count: a top-level key is never indented."""
    rx = re.compile(r"""^(?:%s|"%s"|'%s')[ \t]*:(?:[ \t]+(.*))?$""" % ((re.escape(key),) * 3))
    lines = util.norm_text(text).split("\n")
    for i, line in enumerate(lines):
        m = rx.match(line)
        if not m:
            continue
        value = _yaml_strip_comment(m.group(1) or "").strip()
        if value:
            if value.startswith("[") and value.endswith("]"):
                return True, [v.strip() for v in _yaml_split(value[1:-1], ",") if v.strip()]
            if value[0] in "[{|>&*!":
                return True, None
            return True, [value]
        items = []
        for nxt in lines[i + 1:]:
            s = nxt.strip()
            if not s or s.startswith("#"):
                continue
            if s in ("---", "...") or nxt[0] not in " \t-":
                break                   # the next document or top-level key
            if s == "-" or s.startswith(("- ", "-\t")):
                item = _yaml_strip_comment(s[1:]).strip()
                if not item or item[0] in "[{|>&*!":
                    return True, None
                items.append(item)
            else:
                return True, None
        return True, items
    return False, None


def toml_key(text):
    """Split a TOML key (`a."b c".d`) into its parts, or None if it is not a key."""
    parts, i, n = [], 0, len(text)
    while True:
        while i < n and text[i] in " \t":
            i += 1
        if i >= n:
            return None
        if text[i] in "\"'":
            quote, j, buf = text[i], i + 1, []
            while j < n and text[j] != quote:
                if quote == '"' and text[j] == "\\" and j + 1 < n:
                    j += 1
                buf.append(text[j])
                j += 1
            if j >= n:
                return None
            parts.append("".join(buf))
            i = j + 1
        else:
            m = re.match(r"[A-Za-z0-9_-]+", text[i:])
            if not m:
                return None
            parts.append(m.group(0))
            i += m.end()
        while i < n and text[i] in " \t":
            i += 1
        if i == n:
            return parts
        if text[i] != ".":
            return None
        i += 1


def _toml_split(line, stop):
    """(text before the first `stop` character outside quotes, the rest after it), or (None, None)."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == stop:
            return line[:i], line[i + 1:]
    return None, None


def toml_defines(text, table):
    """True if TOML `text` already defines the table `table` (a key list): by a [table] / [[table]] header, by a
    key/value whose dotted key creates it, or by an inline table it would have to extend. Conservative: a line that
    cannot be parsed never counts, a sub-table header ([table.sub]) does not define it."""
    current, in_string = [], None
    for raw in util.norm_text(text).split("\n"):
        line = raw.strip()
        if in_string:                                   # inside a multi-line string
            if line.count(in_string) % 2:
                in_string = None
            continue
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            array = line.startswith("[[")
            inner, _rest = _toml_split(line[2:] if array else line[1:], "]")
            current = toml_key(inner) if inner is not None else None
            if current == table:
                return True
            continue
        key, value = _toml_split(line, "=")
        key = toml_key(key) if key is not None else None
        if key is None:
            continue
        for delim in ('"""', "'''"):
            if value.count(delim) % 2:
                in_string = delim
                break
        if current is None:
            continue
        full = current + key
        if len(current) < len(table) and full[:len(table)] == table:
            return True                                 # dotted keys / an inline table create it
        if table[:len(full)] == full and value.lstrip().startswith("{"):
            return True                                 # an inline parent table cannot be extended
    return False


# --------------------------------------------------------------------------- JSON

class JsonDoc(object):
    """Parsed JSON file that remembers how to write itself back (indent, comments)."""

    def __init__(self, text):
        self.original = text or ""
        self.had_comments = bool(text) and util.has_json_comments(text)
        self.indent = util.detect_json_indent(text) if text else 2
        if not text or not text.strip():
            self.data = OrderedDict()
        elif self.had_comments:
            self.data = util.loads_jsonc(text)
        else:
            self.data = json.loads(text, object_pairs_hook=OrderedDict)
        if not isinstance(self.data, dict):
            raise ValueError("top-level JSON value is not an object")

    def get(self, key, default=None):
        node = self.data
        for part in key:
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, key, value):
        node = self.data
        for part in key[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = OrderedDict()
            node = node[part]
        node[key[-1]] = value

    def existing_parents(self, key):
        """How many leading parents of `key` already exist as objects (so we know which ones we would create)."""
        node, n = self.data, 0
        for part in key[:-1]:
            if not isinstance(node.get(part), dict):
                break
            node = node[part]
            n += 1
        return n

    def blocked_parent(self, key):
        """The first parent of `key` that exists but is not an object (we must not replace it), or None."""
        node = self.data
        for i, part in enumerate(key[:-1]):
            if part not in node:
                return None
            if not isinstance(node[part], dict):
                return key[:i + 1]
            node = node[part]
        return None

    def delete(self, key, keep=0):
        """Delete key, then prune parents that became empty, except the first `keep` (they existed before us)."""
        parents = []
        node = self.data
        for part in key[:-1]:
            if not isinstance(node, dict) or part not in node:
                return
            parents.append((node, part))
            node = node[part]
        if isinstance(node, dict) and key[-1] in node:
            del node[key[-1]]
        # prune empty containers we created
        for depth in range(len(parents) - 1, keep - 1, -1):
            parent, part = parents[depth]
            if isinstance(parent[part], dict) and not parent[part]:
                del parent[part]

    def dumps(self):
        return json.dumps(self.data, indent=self.indent, ensure_ascii=False) + "\n"

    def is_empty(self):
        return not self.data


# --------------------------------------------------------------------------- Unreal ini

class IniDoc(object):
    """Line-based editor for Unreal ini files: keeps comments, order, +/- array lines, encoding and newlines."""

    def __init__(self, raw_bytes):
        if raw_bytes:
            self.text, self.encoding = util.decode(raw_bytes)
        else:
            self.text, self.encoding = "", "utf-8"
        self.newline = util.detect_newline(self.text) if self.text else "\r\n"
        self.lines = util.norm_text(self.text).split("\n")
        if self.lines and self.lines[-1] == "":
            self.lines.pop()

    def _section_ranges(self, section):
        header = ("[%s]" % section).lower()
        ranges = []
        start = None
        for i, line in enumerate(self.lines):
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if start is not None:
                    ranges.append((start, i))
                    start = None
                if s.lower() == header:
                    start = i
        if start is not None:
            ranges.append((start, len(self.lines)))
        return ranges

    def _section_range(self, section):
        ranges = self._section_ranges(section)
        return ranges[-1] if ranges else (None, None)

    def get(self, section, key):
        want = key.lower()
        val = None
        for start, end in self._section_ranges(section):
            for line in self.lines[start + 1:end]:
                s = line.lstrip()
                if not s or s.startswith(";"):
                    continue
                k, sep, v = line.partition("=")
                if sep and k.strip().lower() == want:
                    val = v.strip()
        return val

    def set(self, section, key, value):
        ranges = self._section_ranges(section)
        if not ranges:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.append("[%s]" % section)
            self.lines.append("%s=%s" % (key, value))
            return
        want = key.lower()
        last_hit = None
        for start, end in ranges:
            for i in range(start + 1, end):
                s = self.lines[i].lstrip()
                if not s or s.startswith(";"):
                    continue
                k, sep, _v = self.lines[i].partition("=")
                if sep and k.strip().lower() == want:
                    last_hit = i
        if last_hit is not None:
            self.lines[last_hit] = "%s=%s" % (key, value)
            return
        start, end = ranges[-1]
        insert_at = end
        while insert_at > start + 1 and not self.lines[insert_at - 1].strip():
            insert_at -= 1
        self.lines.insert(insert_at, "%s=%s" % (key, value))

    def delete(self, section, key):
        want = key.lower()
        ranges = self._section_ranges(section)
        if not ranges:
            return
        for start, end in reversed(ranges):
            for i in range(end - 1, start, -1):
                s = self.lines[i].lstrip()
                if not s or s.startswith(";"):
                    continue
                k, sep, _v = self.lines[i].partition("=")
                if sep and k.strip().lower() == want:
                    del self.lines[i]
        for start, end in reversed(self._section_ranges(section)):
            if not any(l.strip() for l in self.lines[start + 1:end]):
                del self.lines[start:end]
        while self.lines and not self.lines[-1].strip():
            self.lines.pop()

    def dumps_bytes(self):
        text = self.newline.join(self.lines) + (self.newline if self.lines else "")
        return util.encode(text, self.encoding)


# --------------------------------------------------------------------------- .uproject

class UprojectDoc(object):
    """Edits the Plugins array of a .uproject while preserving tab indentation, key order and CRLF."""

    def __init__(self, raw_bytes):
        text, self.encoding = util.decode(raw_bytes)
        self.newline = util.detect_newline(text)
        self.indent = util.detect_json_indent(text) or "\t"
        self.data = json.loads(text, object_pairs_hook=OrderedDict)

    def plugin_state(self, name):
        """None if absent, else its Enabled flag."""
        entry = self.get_entry(name)
        return None if entry is None else bool(entry.get("Enabled", True))

    def get_entry(self, name):
        """Copy of the plugin reference, or None."""
        for p in self.data.get("Plugins", []) or []:
            if isinstance(p, dict) and p.get("Name") == name:
                return json.loads(json.dumps(p), object_pairs_hook=OrderedDict)
        return None

    def enable(self, name, extra=None):
        """Enable a plugin. A new entry gets `extra` fields (e.g. TargetAllowList); an existing one only flips Enabled."""
        plugins = self.data.get("Plugins")
        if not isinstance(plugins, list):
            plugins = []
            self.data["Plugins"] = plugins
        for p in plugins:
            if isinstance(p, dict) and p.get("Name") == name:
                p["Enabled"] = True
                return
        entry = OrderedDict([("Name", name), ("Enabled", True)])
        entry.update(extra or {})
        plugins.append(entry)

    def restore(self, name, previous):
        """Put back the entry exactly as it was (`previous` is an entry dict, a bool for old manifests, or None)."""
        plugins = self.data.get("Plugins", []) or []
        for i, p in enumerate(plugins):
            if p.get("Name") == name:
                if previous is None:
                    del plugins[i]
                elif isinstance(previous, dict):
                    plugins[i] = OrderedDict(previous)
                else:
                    p["Enabled"] = bool(previous)
                return

    def dumps_bytes(self):
        text = json.dumps(self.data, indent=self.indent, ensure_ascii=False)
        text = text.replace("\n", self.newline) + self.newline
        return util.encode(text, self.encoding)
