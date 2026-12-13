---
name: uak-clangdb
description: "Use when clangd, clang-tidy or an LSP-based editor or agent needs to understand the project's C++ (go to definition, find references, diagnostics) - generating or refreshing compile_commands.json after adding files or modules, pointing clangd at it, or fixing clangd problems such as missing generated.h headers, PCH errors or unknown MSVC flags."
requires: [cpp]
---
# compile_commands.json for clangd and tools

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Generate
1. Build once so UHT has written the `*.generated.h` files: `{{ paths.uak }} build --target editor`.
2. `{{ paths.uak }} clangdb --target editor`. It runs UBT `-mode=GenerateClangDatabase` and prints where `compile_commands.json` was written.
   Compiler: UBT's GenerateClangDatabase mode asks for Clang unless told otherwise, and Clang on Windows needs LLVM. On Windows `uak clangdb` keeps Clang when it finds `clang-cl.exe` (`%ProgramFiles%\LLVM`, `%LLVM_PATH%`, or Visual Studio's "C++ Clang tools" component) and otherwise passes `-Compiler={% if engine>=5.8 %}VisualStudio2026{% elif ue5 %}VisualStudio2022{% else %}VisualStudio2019{% endif %}`{% if engine<5.4 %} (or the Visual Studio version that is installed){% endif %}, so plain MSVC is enough. Override with `--compiler clang|msvc|<UBT WindowsCompiler name>`. The `clang-cl` line of `{{ paths.uak }} doctor` shows which one applies.
3. Regenerate after adding or removing source files or modules, editing Build.cs/Target.cs, or switching engine versions. `{{ paths.uak }} gen-project-files` does not refresh it.

## 2. Point clangd at it
clangd looks for `compile_commands.json` in each source file's parent folders (and their `build/` subfolders). If the file lives elsewhere, add `.clangd` at the workspace root:
```yaml
CompileFlags:
  CompilationDatabase: path/to/folder/with/the/json
```
or start `clangd --compile-commands-dir=<folder>`. clang-tidy: `clang-tidy -p <folder> <file.cpp>`.

On Windows the entries carry `clang-cl.exe` or MSVC `cl.exe` flags, depending on the compiler above; clangd understands both (clang-cl driver mode). If clangd complains about precompiled headers, remove only the PCH flags:
```yaml
CompileFlags:
  Remove: [/Yu*, /Yc*, /Fp*]
```
Do NOT remove force-includes (`/FI`, `-include`): Unreal defines macros such as `<MODULE>_API` through them.

## 3. Using it well
- The first index of an Unreal project is heavy (engine headers): minutes of CPU and a large `.cache/clangd` folder. If that hurts, `.clangd` can skip background indexing for engine paths (`If: PathMatch` + `Index: Background: Skip`; check your clangd version's docs).
- clangd diagnostics are hints. The authority is `{{ paths.uak }} build`: UHT macros (GENERATED_BODY, UPROPERTY) and `*.generated.h` resolve only when the generated code is current.
- Plain text search (`rg`) still beats clangd for reflection names, config keys and Blueprint-facing strings.

## 4. Keep it local
The file holds absolute, machine-specific paths: never commit it or `.cache/`.
{% if git %}
Add `compile_commands.json` and `.cache/` to `.gitignore` (or `.git/info/exclude`).
{% elif perforce %}
Don't `p4 add` it; list it and `.cache/` in your P4IGNORE file.
{% else %}
Exclude it and `.cache/` from version control.
{% endif %}

## 5. Triage
| Symptom | Fix |
|---|---|
| `'X.generated.h' file not found` | Build once (step 1), then regenerate |
| A new file has no flags or odd diagnostics | It was added after generation: regenerate |
| `unknown argument` or PCH errors | `.clangd` Remove for the PCH flags (section 2) |
| Errors on every UE macro, `_API` undefined | Force-includes were removed, or the database belongs to another engine version: fix `.clangd`, regenerate |
| UBT: `Clang ... must be installed` or Clang too old | `{{ paths.uak }} clangdb --compiler msvc`, or install the LLVM version the engine wants |
| UBT cannot find that Visual Studio version | `{{ paths.uak }} clangdb --compiler <installed one>` (e.g. `VisualStudio2022`) |
| `uak clangdb` fails | `{{ paths.uak }} doctor` (toolchain, engine path); read the UBT error it prints |
| Header-only files resolve poorly | clangd borrows flags from a neighbouring .cpp; make sure some .cpp includes the header |

Report back: where the database was written, whether clangd now resolves the files you needed, and any `.clangd` changes.
