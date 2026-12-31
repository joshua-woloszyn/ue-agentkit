---
id: ue-testing
title: Automated testing
description: "Read before writing or running tests: automation and spec tests, CQTest, functional tests, Gauntlet, naming, and how uak runs them."
placement: root
applies_to: ["Source/**/Tests/**", "Source/**/*Test*.cpp", "Source/**/*Spec.cpp", "Content/**/Tests/**"]
---
## Essentials
{% if bp_only %}
- Run with `{{ paths.uak }} test [Filter] [--json]` (parses the report, non-zero exit on failure). The filter matches any part of a test's full name.
- Blueprint-only: tests are functional tests named `Project.Functional Tests.<map path under /Game>.<actor label>`. Run all with `{{ paths.uak }} test "Project.Functional Tests"`, one map with e.g. `"Project.Functional Tests.Tests.FTEST_Inventory"`.
- Write a Blueprint subclass of `FunctionalTest` in a saved map under `/Game/Tests/`; end every path with `Finish Test`, set a time limit. Unit/spec tests need C++: only with the human's approval.
{% else %}
- Run with `{{ paths.uak }} test [Filter] [--json]` (parses the report, non-zero exit on failure). Filter by prefix, e.g. `{{ project.name }}.Inventory`.
- Name tests `{{ project.name }}.<Area>.<Case>`. Put them in `Private/Tests/` or a test module, inside `#if WITH_DEV_AUTOMATION_TESTS`.
- Unit: `IMPLEMENT_SIMPLE_AUTOMATION_TEST(FMyTest, "{{ project.name }}.Area.Case", EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)`. BDD: `BEGIN_DEFINE_SPEC`/`END_DEFINE_SPEC`.{% if ue5 %} CQTest: `TEST_CLASS`/`TEST_METHOD`/`ASSERT_THAT`.{% endif %}
- Needs a world or gameplay: functional tests (`AFunctionalTest` in a test map). Multi-process or packaged: Gauntlet.
{% endif %}
{% if !plugin_project %}
- Read the last recorded test run without re-running via `{{ paths.uak }} test --last` (`--last --fresh` fails if project files changed after the run).
{% endif %}
- While the editor has this project open, `{{ paths.uak }} test` never starts a second editor beside it: {% if editor_link %}it runs the tests in the open editor through the link{% else %}it stops with exit code 2 (close the editor or pass `--headless`){% endif %}. With the editor closed it runs headless.
- Deterministic: seeded randomness, no frame-time or order dependence, destroy what you spawn.
- Unexpected `Error:` log lines fail a test{% if cpp %}; declare expected ones with `AddExpectedError`{% endif %}.
- Headless runs use `-nullrhi`: rendering and screenshot tests cannot run there; say so instead of forcing them.
- A failing test is a finding. Never delete, skip or weaken a test to pass a gate without the human agreeing.

<!-- details -->
## Details
{% if bp_only %}
### Functional tests (Blueprint)
- Create a Blueprint with parent class `FunctionalTest` and place it in a test map (one map per area, e.g. `/Game/Tests/FTEST_Inventory`); save the map so the test is registered (a map saves as a whole: if it already had unsaved edits, use `{{ paths.uak }} save` so the on-disk map is backed up first).
- Set up in `Event Prepare Test`, act in `Event Start Test`, check with the `Assert ...` nodes (`Assert True`, `Assert Equal (Integer)`, `Assert Is Valid`, ...), and end every path with `Finish Test` (`Succeeded` or `Failed`, plus a message). Set `Time Limit` so a stuck test fails instead of hanging.
- Names come from the map path and the actor label: `/Game/Tests/FTEST_Inventory` with an actor labelled `Stack` is `Project.Functional Tests.Tests.FTEST_Inventory.Stack`. Maps under `/Game/Developers` are skipped by default.
- Disable a test with its `Is Enabled` flag only with the human's agreement, and report it.

### Data checks
- Asset rules (naming, missing references, Data Table values): a Blueprint subclass of `EditorValidatorBase` (Data Validation plugin) overriding `Can Validate Asset` and `Validate Loaded Asset`; run with Validate Data in the Content Browser.
- One-off audits: Editor Utility Blueprints or editor Python.

### C++ tests
- Unit tests, Automation Specs and CQTest are C++ and need a test module. {% if !modules, !targets, !plugin_project %}Adding one converts this project to C++: only{% else %}Add one only{% endif %} with the human's approval.
{% else %}
### Flags
- Context: `EditorContext`, `ClientContext`, `ServerContext`, `CommandletContext`. Filter: `SmokeFilter` (fast, every run), `EngineFilter`, `ProductFilter` (project tests), `PerfFilter`, `StressFilter`.
{% if engine>=5.5 %}
- `EAutomationTestFlags` is an `enum class` in this engine: combine with `|`; the context mask is `EAutomationTestFlags_ApplicationContextMask`.
{% endif %}

### Simple test
```cpp
#if WITH_DEV_AUTOMATION_TESTS
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FInventoryStackTest, "{{ project.name }}.Inventory.Stack",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
bool FInventoryStackTest::RunTest(const FString& Parameters)
{
	FInventory Inv;
	Inv.Add(TEXT("Potion"), 3);
	TestEqual(TEXT("stack count"), Inv.Count(TEXT("Potion")), 3);
	return true;
}
#endif
```

### Spec
`BEGIN_DEFINE_SPEC(FMySpec, "{{ project.name }}.Area", Flags)` member fields `END_DEFINE_SPEC(FMySpec)`; implement `void FMySpec::Define()` with `Describe("...", [this]{ BeforeEach(...); It("...", [this]{ TestTrue(...); }); })`. Use `LatentIt` with a `FDoneDelegate` for async work.

{% if ue5 %}
### CQTest
Module `CQTest` (in `Engine/Source/Developer/CQTest` on recent UE5 versions; add it only to the test module):
`TEST_CLASS(FMyTests, "{{ project.name }}.Area") { BEFORE_EACH() {...} TEST_METHOD(Adds_Items) { ASSERT_THAT(AreEqual(2, Count)); } };`
{% endif %}

### Latent and world tests
- `ADD_LATENT_AUTOMATION_COMMAND(FEngineWaitLatentCommand(1.0f))`; custom commands with `DEFINE_LATENT_AUTOMATION_COMMAND_ONE_PARAMETER`.
- Functional tests: place `AFunctionalTest` (or a C++/Blueprint subclass) in a map under `/Game/Tests/`; finish with `FinishTest(EFunctionalTestResult::Succeeded, TEXT(""))` and set a time limit. They are named `Project.Functional Tests.<map path>.<actor label>`, so filter them with `"Project.Functional Tests"`, not the `{{ project.name }}.` prefix.
{% endif %}

### Gauntlet
UAT `RunUnreal -project=<uproject> -platform=Win64 -configuration=Development -build=<staged build> -test=<TestNode>`; test nodes are C# classes in an `*.Automation.csproj`. Use it for multi-process, device and soak tests; check the arguments against this engine's Gauntlet docs.

### Running in the editor
Session Frontend > Automation, or console `Automation RunTests {% if bp_only %}Project.Functional Tests{% else %}{{ project.name }}.{% endif %}` (`Automation List` shows names). Reports and logs land under `Saved/`.

### Tests and the open editor
- `{{ paths.uak }} test` with the editor open: {% if editor_link %}the tests run inside the open editor through the link{% if native_mcp %} (automation toolset){% else %} (`ue_run_tests` plus log polling){% endif %}, so the editor's state (loaded map, dirty packages, preferences) is the test's state{% else %}no editor link is configured, so it stops with exit code 2: close the editor or pass `--headless`{% endif %}. Never start a headless editor beside the open one yourself: on exit it rewrites the user's `Saved/Config/<Platform>Editor/*.ini`. `{{ paths.uak }} test --headless` is safe because it uses an isolated `Saved/` folder.
- Background play-in-editor (PIE, the editor's play mode) is throttled by the editor preference "Use Less CPU when in Background", so timer-driven server logic under-samples while the editor window is not in front. Sub-step the logic in the test (advance it by fixed steps instead of waiting wall-clock time), or ask the human to turn that preference off for the run; do not loosen the assertion.
- The editor can start on an empty untitled map, so a play test must open its known test map explicitly (`/Game/Tests/<Map>`) before playing; never rely on whatever map is loaded.
- Removed graph nodes stay in memory through the undo history (unreferenced, not saved), so an "object still exists" check right after a deletion is misleading until the undo buffer is cleared or the editor restarts. Check the graph's node list or the saved asset instead.
{% if multiplayer %}

### Multiplayer
Reproduce network bugs multi-process: `{{ paths.uak }} server --background` and `{{ paths.uak }} clients 2 --net bad`. Single-process PIE hides ownership and timing bugs.
{% endif %}
