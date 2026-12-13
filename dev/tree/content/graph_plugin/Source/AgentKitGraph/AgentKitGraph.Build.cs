// UE AgentKit: Blueprint graph access for coding agents (editor module).
using UnrealBuildTool;

public class AgentKitGraph : ModuleRules
{
	public AgentKitGraph(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core",
			"CoreUObject",
			"Engine"
		});

		PrivateDependencyModuleNames.AddRange(new string[]
		{
			"UnrealEd",
			"BlueprintGraph",
			"Json",
			// graph screenshot: SGraphEditor (declared in UnrealEd, built by GraphEditor), FSlateApplication::TakeScreenshot,
			// FImageUtils (Engine; ImageCore for its headers on UE 5.1+)
			"GraphEditor",
			"Slate",
			"SlateCore",
			"InputCore",
			"ImageCore"
		});
	}
}
