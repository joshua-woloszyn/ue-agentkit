# Helper Script for Multi-Line UPROPERTY and Super:: Audit

**Read-only roles (`code-reviewer`) write no files at all, scratch files included:** use the `rg`/`grep` commands in `SKILL.md` directly and inspect candidate headers/implementations in context instead of saving a script.

For writable specialists (`gameplay-engineer`, `systems-engineer`) or the Director: save as `{{ paths.agentkit }}.local/scratch/cpp_audit_scan.py` and run `python3 {{ paths.agentkit }}.local/scratch/cpp_audit_scan.py {{ paths.project }}Source` (inspects `.h` and `.cpp` files without modifying project files).

{% raw %}
```python
import os, re, sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "Source"
UOBJ_MEMBER = re.compile(r"^\s*(?:TObjectPtr<\s*[UA][A-Z]\w*\s*>|[UA][A-Z]\w*\s*\*|T(?:Array|Map|Set)<\s*(?:TObjectPtr<)?[UA][A-Z]\w*)\b[^;(]*;")
SUPER_METHODS = ("BeginPlay", "EndPlay", "Tick", "TickComponent", "PostInitializeComponents",
                 "SetupPlayerInputComponent", "GetLifetimeReplicatedProps")
DEF_RE = re.compile(r"^\s*(?:void|bool)\s+\w+::(" + "|".join(SUPER_METHODS) + r")\s*\(")

def has_uproperty_above(lines, idx):
    for j in range(idx - 1, max(-1, idx - 6), -1):
        s = lines[j].strip()
        if not s or s.startswith("//"):
            continue
        if "UPROPERTY" in s:
            return True
        if s.endswith(";") or s.endswith("{") or s.endswith("}") or s.endswith(":"):
            return False
    return False

for dp, _, files in os.walk(ROOT):
    for fn in sorted(files):
        p = os.path.join(dp, fn)
        if fn.endswith(".h"):
            lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
            in_uclass = any("UCLASS(" in l or "USTRUCT(" in l for l in lines)
            if not in_uclass:
                continue
            for i, line in enumerate(lines):
                if UOBJ_MEMBER.match(line) and "TWeakObjectPtr" not in line and "TStrongObjectPtr" not in line:
                    if not has_uproperty_above(lines, i):
                        print(f"[GC?] {p}:{i+1}: {line.strip()}")
        elif fn.endswith(".cpp"):
            lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
            for i, line in enumerate(lines):
                m = DEF_RE.match(line)
                if m:
                    name = m.group(1)
                    depth, body, started = 0, [], False
                    for j in range(i, min(len(lines), i + 120)):
                        body.append(lines[j])
                        depth += lines[j].count("{") - lines[j].count("}")
                        if "{" in lines[j]:
                            started = True
                        if started and depth <= 0:
                            break
                    if f"Super::{name}" not in "\n".join(body):
                        print(f"[Super?] {p}:{i+1}: missing Super::{name}")
```
{% endraw %}

Always inspect every reported line in context before filing a finding (headers with multiple classes, custom macros, or intentional non-Super overrides may be false positives).
