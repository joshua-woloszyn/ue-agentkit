---
name: uak-test
description: "Use when you need to run Unreal automation tests headless or in the live editor, choose a test filter, write a new test (simple automation test, Automation Spec, functional test or CQTest), or triage failing, timing-out or missing tests and decide whether the code or the test is wrong."
---
# Automation tests ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Run
{% if bp_only %}
```
{{ paths.uak }} test "Project.Functional Tests"                              # every functional test (all test maps)
{{ paths.uak }} test "Project.Functional Tests.Tests.FTEST_Inventory"        # one map: /Game/Tests/FTEST_Inventory
{{ paths.uak }} test "Project.Functional Tests.Tests.FTEST_Inventory" --json # machine-readable result
```
- This project is Blueprint-only, so its tests are functional tests, named `Project.Functional Tests.<map path under /Game, dots for slashes>.<actor label>`. Quote the filter (it contains a space).
- The filter is matched against full test names (Automation RunTests semantics, any part of the name). `{{ project.name }}.<Area>` matches no functional test, and uak then fails with "no tests matched".
{% else %}
```
{{ paths.uak }} build --target editor                       # tests run in the editor binary: build C++ changes first
{{ paths.uak }} test {{ project.name }}.                     # headless: tests whose name contains the prefix
{{ paths.uak }} test {{ project.name }}.Inventory --json     # machine-readable result
{{ paths.uak }} test "Project.Functional Tests" --timeout 1800
```
- The filter is matched against full test names (Automation RunTests semantics). Keep it narrow: an empty or broad filter (`Project`, `System`) can run thousands of engine tests.
- Functional tests are named `Project.Functional Tests.<map path>.<actor label>`, so the `{{ project.name }}.` filter does not select them: run them with `"Project.Functional Tests"`.
{% if !plugin_project %}
- `uak test` starts a new editor process, which loads the module DLLs on disk. Live Coding ({% if editor_link %}what `uak build` does while the editor is open{% else %}Ctrl+Alt+F11 in the open editor{% endif %}) patches only the running editor, so `uak test` refuses (exit 2) while Live Coding changes are missing from those DLLs: {% if editor_link %}run the tests in the open editor (below), or {% endif %}save, close the editor, run `{{ paths.uak }} build`, then test. `--force` tests the old code anyway.
{% endif %}
{% endif %}
- uak exits non-zero when any test fails and prints each failure. `--timeout SEC` bounds the whole run.
{% if !plugin_project %}
- Every run that starts, headless or in the open editor, writes `{{ paths.agentkit }}.local/last-test.json`: the verdict, the counts and the tests by name with their state (`pass`, `fail`, `skipped`, `unknown`). A headless run also has each failed test's error messages; a run in the open editor has names and states only{% if native_mcp %} (through Epic's toolset: names only, state `unknown`, plus the editor's own result text){% endif %}. A run that broke off (the editor's link died, uak was stopped) is kept as "did not finish", never as the result of the run before it.
- `{{ paths.uak }} test --last` prints that file without running anything (`--json`: the whole file plus its age). It exits 0 only when that run is known to have passed, and 1 when it failed, did not finish, or uak could not read its result ("NOT KNOWN"). It names files under `Source/`, `Plugins/`, `Config/` and `Content/` that were changed after the run (by their time stamps, whoever changed them); `--last --fresh` then exits 1. A reviewer or the Director reads this instead of a summary someone pasted.
{% endif %}
- Headless runs may have no real rendering: screenshot or GPU-dependent tests belong in the live editor.
{% if bridge %}
- Editor open: MCP tool `ue_run_tests` (`filter`) on `unreal-mcp`; read results with `ue_log_tail`.
{% elif native_mcp %}
- Editor open: `{{ paths.uak }} test` runs the filter through Epic's automation toolset for you.
  - To drive it yourself: `list_toolsets`, then `{{ mcp_describe }}` to verify the exact toolset and parameter names{% if engine>=5.9 %} (UE 5.9 preview names and schemas may differ from 5.8){% endif %}, then `call_tool` on the toolset whose name ends in `AutomationTestToolset`.
  - On 5.8: `DiscoverTests {}` once per session, `ListTests {"nameFilter": "", "tagFilter": "", "limit": 0}`, `RunTests {"testNames": [...]}` or `RunTestsByFilter {"filterExpression": "StartsWith:{{ project.name }}."}`, then `GetTestResults {}` and `GetTestStatus {}`. The results JSON is Epic's and may change between engine versions: read it, do not parse it blindly.
{% endif %}
- Headless runs use their own Saved/ folder (`-UserDir=` into `{{ paths.agentkit }}.local/headless`), so the editor log of a headless run is there, not in the project's `Saved/Logs`; `--shared-saved` uses the project's Saved/ instead.

## 2. Write a test
{% if bp_only %}
Functional test (Blueprint, needs a world):
1. Create a Blueprint whose parent class is `FunctionalTest` (e.g. `/Game/Tests/BP_FT_InventoryStack`){% if editor_link %} through the editor link{% else %}, or give the human exact steps{% endif %}.
2. In its graph: set up in `Event Prepare Test`, act in `Event Start Test`, check with `Assert True`, `Assert Equal (Integer)`, `Assert Is Valid` and the other `Assert ...` nodes, and end every path with `Finish Test` (`Succeeded` or `Failed`, plus a message).
3. Set `Time Limit` (and `Times Up Result` = Failed) so a stuck test fails instead of hanging.
4. Place it in a test map under `/Game/Tests/` (not `/Game/Developers`, which is skipped), label the actor after the case (`Stack`), and save the map: the saved map registers its tests. A map saves as a whole, so if it already had unsaved changes of the human's, ask before you save it.
5. Run only the new map: `{{ paths.uak }} test "Project.Functional Tests.Tests.<MapName>"`.

Asset and data rules without a world: a Blueprint subclass of `EditorValidatorBase` (Data Validation plugin) overriding `Can Validate Asset` and `Validate Loaded Asset`, run with Validate Data in the Content Browser.

Unit tests, Automation Specs and CQTest are C++: {% if !modules, !targets, !plugin_project %}adding a test module converts this project to C++, so only with the human's approval{% else %}add a test module only with the human's approval{% endif %}.
{% else %}
Put tests in `Source/<Module>/Private/Tests/` (or a dedicated test module), wrap them in `#if WITH_DEV_AUTOMATION_TESTS` ... `#endif`, and name them `{{ project.name }}.<Area>.<Case>` so one filter finds them all.

Simple test (one case):
```cpp
#include "Misc/AutomationTest.h"
#if WITH_DEV_AUTOMATION_TESTS
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FInventoryAddTest, "{{ project.name }}.Inventory.Add",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
bool FInventoryAddTest::RunTest(const FString& Parameters)
{
    TestEqual(TEXT("count after add"), 1 + 1, 2);
    return true;
}
#endif
```
Automation Spec (several cases; also `BeforeEach`, `AfterEach`, `LatentIt` for async work):
```cpp
#include "Misc/AutomationTest.h"
#if WITH_DEV_AUTOMATION_TESTS
BEGIN_DEFINE_SPEC(FInventorySpec, "{{ project.name }}.Inventory",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
END_DEFINE_SPEC(FInventorySpec)
void FInventorySpec::Define()
{
    Describe(TEXT("Add"), [this]()
    {
        It(TEXT("increments the count"), [this]()
        {
            TestEqual(TEXT("count"), 1 + 1, 2);
        });
    });
}
#endif
```
Functional test (needs a world): subclass `AFunctionalTest` (module `FunctionalTesting`) or its Blueprint, place it in a test map, do the work after `StartTest()`, and end with `FinishTest(EFunctionalTestResult::Succeeded, TEXT("ok"))`. Save the map; its tests are named `Project.Functional Tests.<map path>.<actor label>` (e.g. `Project.Functional Tests.Tests.FTEST_Inventory.Stack` for `/Game/Tests/FTEST_Inventory`). Maps under `/Game/Developers` are skipped by default.
{% if engine>=5.2 %}
CQTest (5.2+): add `CQTest` to the test module's dependencies and enable the CQTest plugin if your engine lists it as one.
```cpp
#include "CQTest.h"
TEST_CLASS(InventoryTests, "{{ project.name }}.Inventory")
{
    TEST_METHOD(Add_IncrementsCount)
    {
        ASSERT_THAT(AreEqual(2, 1 + 1));
    }
};
```
{% endif %}
Then build and run only the new tests: `{{ paths.uak }} test {{ project.name }}.Inventory`.
{% endif %}

## 3. Read failures
| Symptom | Meaning -> action |
|---|---|
{% if bp_only %}
| `Assert ... failed` / `Finish Test` with Failed | Fix the Blueprint logic; change the test only if the requirement changed (say so in your hand-back) |
| Failure quoting an error log line | Any `Error:` logged during a test fails it: fix the cause (often `Accessed None` or a Blueprint compile error) |
| Timeout | `Finish Test` is never reached on some path, or `Time Limit` is too low. Check `{{ paths.uak }} logs --tail 200` before raising `--timeout` |
| No tests found / 0 run | Filter does not start with `Project.Functional Tests`, the map was not saved, it sits under `/Game/Developers`, or the test's `Is Enabled` is off |
{% else %}
| `Expected 'count' to be 2, but it was 3` | Assertion failed: fix the code; change the test only if the requirement changed (say so in your hand-back) |
| Failure quoting an error log line | Any `Error:` logged during a test fails it. Fix the cause, or if the error is expected: `AddExpectedError(TEXT("pattern"), EAutomationExpectedErrorFlags::Contains, 1);` |
| Timeout | A latent command never finished (missing FinishTest, waiting on a world that never ticks). Check `{{ paths.uak }} logs --tail 200` before raising `--timeout` |
| No tests found / 0 run | Filter typo (functional tests need `Project.Functional Tests`), test outside `WITH_DEV_AUTOMATION_TESTS`, module not part of the editor target, or a stale build |
{% endif %}
| Crash | `{{ paths.uak }} logs --crash` (see the uak-logs skill) |
| Passes alone, fails in a batch | Shared state between tests (singletons, CDOs, leftover actors): clean up {% if bp_only %}at the end of each test{% else %}in `AfterEach`{% endif %} |

- Re-run a failing test 2-3 times before calling it flaky. Never disable or delete a failing test without reporting it.
- Report: filter used, pass/fail counts, each failure (test name, message, {% if bp_only %}asset and node{% else %}file:line{% endif %}), and what you changed.
