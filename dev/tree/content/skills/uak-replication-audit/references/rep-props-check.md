# Replicated-property registration check

Automates Step 1 of the uak-replication-audit skill: every `UPROPERTY(... Replicated ...)` or `ReplicatedUsing` member must be registered for its class with a `DOREPLIFETIME*` macro (or `DISABLE_REPLICATED_PROPERTY`). Python 3.7+, standard library only.

Save the script under `{{ paths.agentkit }}.local/scratch/rep_props_check.py` (never outside the repository) and run it with any Python 3.7+, for example the interpreter listed in `{{ paths.agentkit }}.local/python.txt` (read-only roles such as `code-reviewer` inspect the files directly without writing scripts, or ask the Director to delegate running this script):
```
python {{ paths.agentkit }}.local/scratch/rep_props_check.py {{ paths.project }}Source {{ paths.project }}Plugins
```
It prints one line per unregistered property (`file:line Class::Member`) and exits with 1 if it found any. It is a heuristic (macros, `#if` blocks and unusual formatting can fool it), so confirm each hit in the code before reporting it.

{% raw %}
```python
import re
import sys
from pathlib import Path

roots = [Path(p) for p in (sys.argv[1:] or ["Source", "Plugins"]) if Path(p).exists()]
CLASS_RE = re.compile(r"^\s*(?:class|struct)\s+(?:[A-Z0-9_]+_API\s+)?([AUF]\w+)\b[^;]*$")
REG_RE = re.compile(
    r"(?:DOREPLIFETIME(?:_CONDITION_NOTIFY|_CONDITION|_WITH_PARAMS_FAST_STATIC_ARRAY"
    r"|_WITH_PARAMS_FAST|_WITH_PARAMS)?|DISABLE_REPLICATED_PROPERTY(?:_FAST)?)"
    r"\s*\(\s*(\w+)\s*,\s*(\w+)")
OWNER_RE = re.compile(r"(\w+)::GetLifetimeReplicatedProps")
MEMBER_RE = re.compile(r"(\w+)\s*(?:\[[^\]]*\])?\s*(?::\s*\d+)?\s*(?:=[^;]*|\{[^;]*\})?\s*;")


def source_files(ext):
    for root in roots:
        for path in root.rglob("*" + ext):
            yield path


def read(path):
    return path.read_text(encoding="utf-8", errors="replace")


def split_uproperty(text):
    """Return (specifiers, rest of text after the closing parenthesis)."""
    start = text.find("UPROPERTY(") + len("UPROPERTY(")
    depth, k = 1, start
    while k < len(text) and depth:
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            depth -= 1
        k += 1
    return text[start:k - 1], text[k:]


registered = set()
for path in source_files(".cpp"):
    text = read(path)
    owners = OWNER_RE.findall(text)
    for cls, prop in REG_RE.findall(text):
        for owner in (owners if cls == "ThisClass" else [cls]):
            registered.add((owner, prop))

missing = []
for path in source_files(".h"):
    lines = read(path).splitlines()
    current = None
    i = 0
    while i < len(lines):
        m = CLASS_RE.match(lines[i])
        if m:
            current = m.group(1)
        if "UPROPERTY(" in lines[i]:
            start = i
            text = lines[i]
            while text.count("(") > text.count(")") and i + 1 < len(lines):
                i += 1
                text += " " + lines[i]
            spec, decl = split_uproperty(text)
            if re.search(r"\bReplicated(Using)?\b", spec):
                j = i + 1
                while ";" not in decl and j < len(lines):
                    decl += " " + lines[j].strip()
                    j += 1
                mm = MEMBER_RE.search(decl)
                if mm and current and (current, mm.group(1)) not in registered:
                    missing.append("%s:%d %s::%s" % (path, start + 1, current, mm.group(1)))
        i += 1

for line in missing:
    print(line)
print("%d unregistered replicated properties" % len(missing))
sys.exit(1 if missing else 0)
```
{% endraw %}

Typical false positives: properties registered through a custom macro or a base-class helper, classes declared inside `#if` blocks, and members of nested types. It does not check the other Step 1 items (the `Super::` call, the `Net/UnrealNetwork.h` include, OnRep declarations, `bReplicates`); do those by hand.
