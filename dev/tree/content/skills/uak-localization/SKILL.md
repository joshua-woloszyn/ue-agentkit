---
name: uak-localization
description: "Use when writing, auditing or gathering localizable text in Unreal: enforcing FText with LOCTEXT/NSLOCTEXT and String Tables, catching FText::FromString bugs that break translation, culture-aware vs culture-invariant formatting, running GatherText without dirtying unrelated assets, and testing with pseudo-localization."
requires: ["features:localization"]
roles: [ui-engineer, gameplay-engineer, code-reviewer]
---
# Localization and String Tables

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**Read-only reviewers (`code-reviewer`):** run Section 3 (Static localization audit) only and report findings without editing files.

## 1. Player-facing text rules (`FText` and String Tables)
- **Every user-facing string MUST be `FText`** backed by a stable Namespace + Key:
{% if cpp %}
  - In `.cpp` files, wrap module text with `#define LOCTEXT_NAMESPACE "MyFeature"` at top and `#undef LOCTEXT_NAMESPACE` at bottom, then use `LOCTEXT("UniqueKey", "Default English text")` — or `NSLOCTEXT("Namespace", "UniqueKey", "...")` in headers/shared helpers.
  - **String Tables (`UStringTable`, `ST_`):** prefer String Tables (`LOCTABLE("/Game/Localization/ST_UI.ST_UI", "Btn_Play")` or `FText::FromStringTable(TableId, Key)`) for shared UI labels, item descriptions, and dialogue so translators edit centralized keys and assets reuse exact keys without copy-paste drift.
  - **Formatting:** compose dynamic UI sentences with `FText::Format(LOCTEXT("PickupMsg", "Picked up {Count} {Item}"), Args)` (using named `{Arg}` placeholders so other languages can reorder grammar!). **Never** concatenate translated fragments with `FString` `+` or `FString::Printf`.
  - **Numbers & culture:** use `FText::AsNumber`, `FText::AsPercent`, `FText::AsCurrency`, or `FText::AsDateTime` for localized display. Reserve `FText::AsCultureInvariant(...)` strictly for non-translatable technical strings (player usernames, server IDs, version strings, debug counters).
{% else %}
  - Use **Text** variables (`FText`) backed by **String Tables** (`ST_`) for all Widget Blueprint labels, item names, prompts, and dialogue.
  - Use the **Format Text** node with named arguments (`{Count} {Item}`) instead of **Append** string nodes so translators can reorder sentences per language.
{% endif %}

## 2. Never break localization with `FText::FromString`
- `FText::FromString(TEXT("Play"))` and `FText::FromName(...)` create **culture-invariant** text that is completely invisible to Unreal's GatherText pipeline and will NEVER be translated!
- Use `FText::FromString` ONLY for runtime non-localizable data (user-typed names, file paths, debug output) — and prefer `FText::AsCultureInvariant(...)` to make that intent explicit during code review.

## 3. Static localization audit (read-only)
{% if cpp %}
```
S="{{ paths.project }}Source {{ paths.project }}Plugins"
rg -n "FText::FromString\s*\(|FText::FromName\s*\(" $S -g "*.h" -g "*.cpp"
rg -n "SetText\s*\(\s*FText::FromString" $S -g "*.cpp"
rg -n "#define\s+LOCTEXT_NAMESPACE\b" $S -g "*.h" -g "*.cpp"
```
Flag:
- Any `FText::FromString(TEXT("..."))` / `FText::FromString(FString::Printf(...))` passed into `SetText`, UI structs, notifications, or gameplay prompts (High: untranslatable UI).
- Missing `#undef LOCTEXT_NAMESPACE` (or `#define LOCTEXT_NAMESPACE` leaked from a `.h` header into other translation units!).
- String concatenation (`+`, `Append`, `FString::Printf`) constructing human sentences instead of `FText::Format`.
{% else %}
Inspect touched Widget Blueprints and Data Assets to ensure every player-facing Text property is linked to a String Table or marked Localizable (not built via String Append -> ToText).
{% endif %}

## 4. GatherText pipeline & clean VCS hygiene
- Run Unreal's GatherText commandlet with the editor closed (pointing at the project's localization target ini under `{{ paths.project }}Config/Localization/`):
  `<EditorCmd> {{ paths.project }}{{ project.uproject }} -run=GatherText -config="Config/Localization/Game_Gather.ini" -unattended -nopause -nosplash -nullrhi`
- Inspect `git status` / `p4 opened` afterward: ensure only the intended `Content/Localization/<Target>/` manifest/archive/locres files changed and no unrelated `.uasset` was dirtied.

## 5. Verification
- Test with pseudo-localization (`-culture=en-US-POSIX` / `-EnableLocalizationId` or console `Localization.ShowKeys` / `Culture=es` in PIE) to immediately spot any hardcoded untranslated strings (strings that do NOT transform under pseudo-loc are broken!).
- {% if cpp %}Run `{{ paths.uak }} build` and `{{ paths.uak }} test` (verifying key lookup from String Tables returns non-missing text, never `<MISSING STRING TABLE ENTRY>`).{% else %}Compile touched widgets and verify zero `<MISSING STRING TABLE ENTRY>` warnings in `{{ paths.uak }} logs --errors`.{% endif %}
