"""Tiny template engine + condition evaluator (the syntax is below; the facts and condition words users may name are
listed at the end of AgentKit/custom/README.md, from content/instructions/custom_README.md).

    {{ dotted.name }}
    {% if cond, cond %} ... {% elif cond %} ... {% else %} ... {% endif %}
    {% for x in list %} ... {% endfor %}
    {% raw %} ... {% endraw %}
"""

import re

_MISSING = object()


class TemplateError(ValueError):
    """A mistake in a template. 7.1: `line` is the line of the tag in the file (None when not known) and `source`
    the file, set by whoever knows it (render's `source`), so that setup can name both in a plain message."""

    def __init__(self, message, line=None, source=None):
        ValueError.__init__(self, message)
        self.message = message
        self.line = line
        self.source = source

    def plain(self):
        """The mistake in plain words, with the file and the line when they are known."""
        where = self.source or "a template"
        if self.line:
            where += ", line %d" % self.line
        return "%s: %s" % (where, self.message)


# --------------------------------------------------------------------------- lookups / conditions

def lookup(context, name, default=_MISSING):
    """Resolve a dotted name against a stack of dicts (innermost first)."""
    parts = name.split(".")
    for scope in context:
        if parts[0] in scope:
            value = scope[parts[0]]
            for part in parts[1:]:
                if isinstance(value, dict) and part in value:
                    value = value[part]
                else:
                    value = _MISSING
                    break
            if value is not _MISSING:
                return value
    if default is _MISSING:
        raise KeyError(name)
    return default


_COMPARE = re.compile(r"^([A-Za-z_][\w.]*)\s*(>=|<=|==|!=|>|<)\s*(.+)$")


def _version_tuple(text):
    out = []
    for piece in str(text).split("."):
        try:
            out.append(int(piece))
        except ValueError:
            out.append(0)
    while len(out) < 2:
        out.append(0)
    return tuple(out[:2])


def check(cond, facts):
    """Evaluate one condition string against facts (a dict or a context stack)."""
    context = facts if isinstance(facts, list) else [facts]
    cond = cond.strip()
    if not cond:
        return True
    if cond.startswith("!"):
        return not check(cond[1:], context)
    m = _COMPARE.match(cond)
    if m:
        name, op, rhs = m.group(1), m.group(2), m.group(3).strip()
        if name == "engine":
            lhs_v = (int(lookup(context, "engine.major", 0) or 0), int(lookup(context, "engine.minor", 0) or 0))
            rhs_v = _version_tuple(rhs)
        else:
            raw = lookup(context, name, None)
            try:
                lhs_v, rhs_v = float(raw), float(rhs)
            except (TypeError, ValueError):
                lhs_v, rhs_v = str(raw), rhs
        return {
            ">=": lhs_v >= rhs_v, "<=": lhs_v <= rhs_v, ">": lhs_v > rhs_v,
            "<": lhs_v < rhs_v, "==": lhs_v == rhs_v, "!=": lhs_v != rhs_v,
        }[op]
    if "=" in cond:
        name, values = cond.split("=", 1)
        actual = lookup(context, name.strip(), None)
        return str(actual if actual is not None else "") in [v.strip() for v in values.split("|")]
    if ":" in cond:
        name, item = cond.split(":", 1)
        container = lookup(context, name.strip(), None) or []
        return item.strip() in container
    return bool(lookup(context, cond, False))


def check_all(conds, facts):
    if not conds:
        return True
    if isinstance(conds, str):
        conds = split_conditions(conds)
    return all(check(c, facts) for c in conds)


def split_conditions(text):
    return [c.strip() for c in text.split(",") if c.strip()]


# --------------------------------------------------------------------------- parsing

_TOKEN = re.compile(r"({{.*?}}|{%.*?%})", re.S)
_STANDALONE = re.compile(r"^[ \t]*({%[^\n]*?%})[ \t]*(?:\n|\Z)", re.M)
_RAW = re.compile(r"{%\s*raw\s*%}(.*?){%\s*endraw\s*%}", re.S)


class _Node(object):
    __slots__ = ("kind", "value", "children", "branches", "else_children", "var", "iterable")

    def __init__(self, kind, value=None):
        self.kind = kind
        self.value = value
        self.children = []
        self.branches = []        # if: [(conds, children)]
        self.else_children = None
        self.var = None
        self.iterable = None


def _tag_lines(text):
    """7.1: the line in the file of every {% %} tag outside raw blocks, in order: the parser works on a text whose
    lines have moved (raw blocks taken out, the line of a tag that stands alone removed), so the line of its nth
    tag is looked up here."""
    blank = _RAW.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return [blank.count("\n", 0, m.start()) + 1 for m in _TOKEN.finditer(blank) if m.group(0).startswith("{%")]


def _parse(text):
    raws = []
    lines = _tag_lines(text)

    def stash(m):
        raws.append(m.group(1))
        return "\x00RAW%d\x00" % (len(raws) - 1)

    # Standalone raw tags first so their lines disappear, then stash raw bodies.
    text = re.sub(r"^[ \t]*({%\s*(?:raw|endraw)\s*%})[ \t]*\n", r"\1", text, flags=re.M)
    text = _RAW.sub(stash, text)
    text = _STANDALONE.sub(r"\1", text)

    root = _Node("root")
    stack = [root]
    opened = [None]             # the line of the tag that opened each block on the stack
    count = 0
    for piece in _TOKEN.split(text):
        if not piece:
            continue
        top = stack[-1]
        target = _current_children(top)
        if piece.startswith("{{"):
            target.append(_Node("var", piece[2:-2].strip()))
        elif piece.startswith("{%"):
            line = lines[count] if count < len(lines) else None
            count += 1
            tag = piece[2:-2].strip()
            word = tag.split(None, 1)[0] if tag else ""
            rest = tag[len(word):].strip()
            if word == "if":
                node = _Node("if")
                node.branches.append((split_conditions(rest), []))
                target.append(node)
                stack.append(node)
                opened.append(line)
            elif word == "elif":
                if top.kind != "if" or top.else_children is not None:
                    raise TemplateError("`{% elif %}` without an `{% if %}` before it", line)
                top.branches.append((split_conditions(rest), []))
            elif word == "else":
                if top.kind != "if" or top.else_children is not None:
                    raise TemplateError("`{% else %}` without an `{% if %}` before it", line)
                top.else_children = []
            elif word == "endif":
                if top.kind != "if":
                    raise TemplateError("`{% endif %}` without an `{% if %}` before it", line)
                stack.pop()
                opened.pop()
            elif word == "for":
                m = re.match(r"^(\w+)\s+in\s+([\w.]+)$", rest)
                if not m:
                    raise TemplateError("bad for tag `{%% %s %%}` (write `{%% for x in list %%}`)" % tag, line)
                node = _Node("for")
                node.var, node.iterable = m.group(1), m.group(2)
                target.append(node)
                stack.append(node)
                opened.append(line)
            elif word == "endfor":
                if top.kind != "for":
                    raise TemplateError("`{% endfor %}` without a `{% for %}` before it", line)
                stack.pop()
                opened.pop()
            else:
                raise TemplateError("unknown tag `{%% %s %%}` (the tags are if, elif, else, endif, for, endfor, raw "
                                    "and endraw; text that must hold `{%%` as it is goes between `{%% raw %%}` and "
                                    "`{%% endraw %%}`)" % tag, line)
        else:
            target.append(_Node("text", piece))
    if len(stack) != 1:
        kind = stack[-1].kind
        raise TemplateError("the `{%% %s %%}` block is never closed: add `{%% end%s %%}` after it" % (kind, kind),
                            opened[-1])
    return root, raws


def _current_children(node):
    if node.kind == "if":
        if node.else_children is not None:
            return node.else_children
        return node.branches[-1][1]
    return node.children


# --------------------------------------------------------------------------- rendering

def _fmt(value):
    if value is None:
        return ""
    if value is True:
        return "yes"
    if value is False:
        return "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(_fmt(v.get("name", v) if isinstance(v, dict) else v) for v in value)
    return str(value)


def _render_nodes(nodes, context, strict, out):
    for node in nodes:
        if node.kind == "text":
            out.append(node.value)
        elif node.kind == "var":
            try:
                out.append(_fmt(lookup(context, node.value)))
            except KeyError:
                if strict:
                    raise TemplateError("undefined variable: " + node.value)
        elif node.kind == "if":
            for conds, children in node.branches:
                if check_all(conds, context):
                    _render_nodes(children, context, strict, out)
                    break
            else:
                if node.else_children:
                    _render_nodes(node.else_children, context, strict, out)
        elif node.kind == "for":
            try:
                items = lookup(context, node.iterable)
            except KeyError:
                if strict:
                    raise TemplateError("undefined list: " + node.iterable)
                items = []
            if not isinstance(items, (list, tuple)):
                items = []          # 7.1: a fact that is no list (a custom file's `for x in engine`) gives nothing
            for item in items:
                _render_nodes(node.children, [{node.var: item}] + context, strict, out)


def render(template, facts, strict=False, source=None, line_offset=0):
    """source (7.1): the file the template came from, for the message of a TemplateError; line_offset: how many
    lines of that file stand before the template (a role's or rule's frontmatter)."""
    context = facts if isinstance(facts, list) else [facts]
    out = []
    try:
        root, raws = _parse(template)
        _render_nodes(root.children, context, strict, out)
    except TemplateError as exc:
        if source and not exc.source:
            exc.source = source
            if exc.line and line_offset:
                exc.line += line_offset
        raise
    text = "".join(out)
    text = re.sub(r"\x00RAW(\d+)\x00", lambda m: raws[int(m.group(1))], text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text


def validate(template):
    """Raise TemplateError if tags are unbalanced. Returns True."""
    _parse(template)
    return True
