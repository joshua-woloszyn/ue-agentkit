// UE AgentKit: Blueprint graph access for coding agents.
//
// Every function takes a loaded UBlueprint (editor Python: unreal.EditorAssetLibrary.load_asset(path)) and returns a
// JSON string: {"ok": true, ...} or {"ok": false, "error": "..."}. Nothing here saves; the caller saves the asset
// (unreal.EditorAssetLibrary.save_loaded_asset) after compiling. Editor only. FocusGraph and ScreenshotGraph also need
// the editor's window (Slate with a renderer), so they fail cleanly in commandlets and -nullrhi runs.
#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "AgentKitGraphLibrary.generated.h"

class UBlueprint;

UCLASS()
class AGENTKITGRAPH_API UAgentKitGraphLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/** Graphs of a Blueprint: {"ok", "graphs": [{"name", "kind", "nodes"}]}; kind is ubergraph, function, macro or delegate. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ListGraphs(UBlueprint* Blueprint);

	/** Nodes of one graph with positions, pins and links: {"ok", "nodes": [{"guid", "class", "title", "x", "y", "comment", "pins": [{"name", "direction", "category", "subcategory", "default", "links": ["guid:pin"]}]}]}. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ListNodes(UBlueprint* Blueprint, FName GraphName);

	/** The whole graph, or only the listed nodes (guids from ListNodes), as the editor's copy and paste text. {"ok", "text", "nodes"}. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ExportGraphText(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids);

	/** Paste copy and paste text into the graph, moved by an offset. {"ok", "nodes": [created nodes as in ListNodes]}. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ImportGraphText(UBlueprint* Blueprint, FName GraphName, const FString& Text, int32 OffsetX, int32 OffsetY);

	/** Move nodes. PositionsJson is a JSON array: [{"guid": "...", "x": 0, "y": 0}, ...]. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString SetNodePositions(UBlueprint* Blueprint, FName GraphName, const FString& PositionsJson);

	/** Delete nodes by guid. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString DeleteNodes(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids);

	/** Add a comment box. Color: "R,G,B" or "R,G,B,A" in 0..1, a colour name (teal, orange, purple, green, blue, yellow, pink, red, grey, lime, cyan, magenta), or empty for a colour picked from the text. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString AddComment(UBlueprint* Blueprint, FName GraphName, const FString& Text, int32 X, int32 Y, int32 Width, int32 Height, const FString& Color);

	/** Add a comment box around the listed nodes (node sizes are estimated; Padding in graph units, 40 is a good default). */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString AddCommentAroundNodes(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids, const FString& Text, const FString& Color, int32 Padding);

	/** Lay the graph out: execution flows left to right in rows, data inputs sit above their consumer, comments are left alone. A heuristic; refine with SetNodePositions. Spacing 0 uses the defaults (420 by 180). */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ArrangeGraph(UBlueprint* Blueprint, FName GraphName, int32 ColumnSpacing, int32 RowSpacing);

	/** Net mode of a custom event: Mode is none, server, client or multicast; bReliable adds Reliable. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString SetCustomEventNetMode(UBlueprint* Blueprint, FName EventName, const FString& Mode, bool bReliable);

	/** Replication of a Blueprint variable: Mode is none, replicated or repnotify (RepNotifyFunction names the OnRep function). */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString SetVariableReplication(UBlueprint* Blueprint, FName VariableName, const FString& Mode, FName RepNotifyFunction);

	/** Compile the Blueprint. {"ok", "errors": [...], "warnings": [...], "num_errors", "num_warnings"}; ok is false when there are errors. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString CompileBlueprint(UBlueprint* Blueprint);

	/** Open the Blueprint editor on a graph and bring it to the front. bZoomToFit also fits the view to all nodes; the graph panel applies the zoom over its next frames. {"ok", "graph", "graph_editor": whether the graph editor widget exists now, "zoomed"}. Needs the interactive editor (not a commandlet or -nullrhi run). */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString FocusGraph(UBlueprint* Blueprint, FName GraphName, bool bZoomToFit = false);

	/** Save a PNG of the open graph editor of a graph. Call FocusGraph first and capture on a later frame: the editor lays a newly opened graph out on its next tick (the bridge tool ue_graph_screenshot does the waiting). bZoomToFit asks for a fitted view first, but the panel applies it over its next frames, so for a fitted image pass bZoomToFit to FocusGraph a moment earlier. OutputPath is a .png path; a relative one is taken from the project folder. {"ok", "path", "width", "height"}. */
	UFUNCTION(BlueprintCallable, Category = "AgentKit|Graph")
	static FString ScreenshotGraph(UBlueprint* Blueprint, FName GraphName, const FString& OutputPath, bool bZoomToFit);
};
