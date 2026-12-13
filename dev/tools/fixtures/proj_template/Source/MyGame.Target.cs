using UnrealBuildTool;
public class MyGameTarget : TargetRules { public MyGameTarget(TargetInfo Target) : base(Target) { Type = TargetType.Game; ExtraModuleNames.Add("MyGame"); } }
