"""YAML-lite frontmatter: flat keys, scalars, inline or block lists (the fields are in content/kit/MAINTAINING.md,
"Rules for the content", and AgentKit/custom/README.md)."""

import re
from collections import OrderedDict

_KEY = re.compile(r"^([A-Za-z0-9_.-]+\+?)\s*:\s*(.*)$")   # a trailing + patches a list (roster.merge_meta)


class FrontmatterError(ValueError):
    pass


def split(text):
    """Return (meta OrderedDict, body). Text without frontmatter -> ({}, text)."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return OrderedDict(), text
    end = text.find("\n---", 4)
    if end == -1:
        raise FrontmatterError("unterminated frontmatter")
    head = text[4:end]
    rest = text[end + 4:]
    if rest.startswith("\n"):
        rest = rest[1:]
    return parse(head), rest


def parse(head):
    meta = OrderedDict()
    current_list = None
    for lineno, line in enumerate(head.split("\n"), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- ") or stripped == "-":
            if current_list is None:
                raise FrontmatterError("list item without key on line %d" % lineno)
            meta[current_list].append(_scalar(stripped[1:].strip()))
            continue
        m = _KEY.match(line)
        if not m or line[0].isspace():
            raise FrontmatterError("cannot parse line %d: %r" % (lineno, line))
        key, value = m.group(1), _strip_comment(m.group(2)).strip()
        if value == "":
            meta[key] = []
            current_list = key
            continue
        current_list = None
        meta[key] = _value(value)
    return meta


def _strip_comment(value):
    out, quote, i, n = [], None, 0, len(value)
    while i < n:
        ch = value[i]
        if quote:
            if quote == '"' and ch == "\\" and i + 1 < n:
                out.append(ch)
                out.append(value[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or value[i - 1].isspace()):
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _value(value):
    if value.startswith("[") and value.endswith("]"):
        return [_scalar(v) for v in _split_inline(value[1:-1])]
    return _scalar(value)


def _split_inline(inner):
    items, buf, quote, i, n = [], [], None, 0, len(inner)
    while i < n:
        ch = inner[i]
        if quote:
            if quote == '"' and ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(inner[i + 1])
                i += 2
                continue
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == ",":
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if "".join(buf).strip():
        items.append("".join(buf).strip())
    return [i for i in items if i != ""]


_DQ_UNESCAPE = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def _scalar(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        if value[0] == '"':
            return re.sub(r'\\([nrt"\\])', lambda m: _DQ_UNESCAPE[m.group(1)], inner)
        return inner.replace("''", "'")
    low = value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if re.match(r"^-?\d+$", value):
        return int(value)
    return value


# "@" may not start a plain YAML scalar (reserved indicator); inside inline flow lists, "," must also be quoted
_PLAIN_SAFE = re.compile(r"^[A-Za-z0-9_./()+-][A-Za-z0-9 _./@()+'-]*$")
_PLAIN_SAFE_SCALAR = re.compile(r"^[A-Za-z0-9_./()+-][A-Za-z0-9 _./@()+,'-]*$")


def quote(value, in_list=False):
    """Serialize a scalar for YAML output (also valid for most agents' frontmatter parsers)."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    text = str(value)
    pat = _PLAIN_SAFE if in_list else _PLAIN_SAFE_SCALAR
    if pat.match(text) and text.lower() not in ("true", "false", "null", "yes", "no", "on", "off") \
            and not re.match(r"^-?\d", text) and not text.endswith(" ") and text != "-" and not text.startswith("- "):
        return text
    esc = (text.replace("\\", "\\\\").replace('"', '\\"')
           .replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t"))
    return '"' + esc + '"'


def dump(meta):
    """Serialize an ordered mapping to a frontmatter block (with --- fences)."""
    lines = ["---"]
    for key, value in meta.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            lines.append("%s: [%s]" % (key, ", ".join(quote(v, in_list=True) for v in value)))
        else:
            lines.append("%s: %s" % (key, quote(value)))
    lines.append("---")
    return "\n".join(lines) + "\n"
