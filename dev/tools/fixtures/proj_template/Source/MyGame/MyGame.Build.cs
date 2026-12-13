using UnrealBuildTool;
public class MyGame : ModuleRules { public MyGame(ReadOnlyTargetRules Target) : base(Target) { PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "InputCore" }); } }
