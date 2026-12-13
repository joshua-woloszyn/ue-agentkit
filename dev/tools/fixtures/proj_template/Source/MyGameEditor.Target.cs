using UnrealBuildTool;
public class MyGameEditorTarget : TargetRules { public MyGameEditorTarget(TargetInfo Target) : base(Target) { Type = TargetType.Editor; ExtraModuleNames.Add("MyGame"); } }
