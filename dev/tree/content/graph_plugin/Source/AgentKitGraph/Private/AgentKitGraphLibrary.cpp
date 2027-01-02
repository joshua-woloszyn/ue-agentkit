// UE AgentKit: Blueprint graph access for coding agents. See AgentKitGraphLibrary.h.
//
// Only long-stable editor APIs are used (the same ones the editor's own copy, paste, delete and compile actions
// call), so this compiles against UE 4.26 through 5.x without version branches except where noted. The graph
// screenshot uses the calls behind the editor's own widget screenshots (Slate's TakeScreenshot, FImageUtils PNG);
// only the PNG encoder differs between UE4 and UE5 (SavePng).
#include "AgentKitGraphLibrary.h"

#include "Runtime/Launch/Resources/Version.h"
#include "CoreGlobals.h"
#include "Engine/Blueprint.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphNode.h"
#include "EdGraph/EdGraphPin.h"
#include "EdGraphSchema_K2.h"
#include "EdGraphNode_Comment.h"
#include "EdGraphUtilities.h"
#include "K2Node_Event.h"
#include "K2Node_CustomEvent.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Kismet2/CompilerResultsLog.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "Logging/TokenizedMessage.h"
#include "Misc/Crc.h"
#include "Misc/Guid.h"
#include "UObject/UnrealType.h"
#include "UObject/ObjectMacros.h"
#include "GraphEditor.h"
#include "Framework/Application/SlateApplication.h"
#include "Layout/WidgetPath.h"
#include "Widgets/SWidget.h"
#include "ImageUtils.h"
#include "HAL/FileManager.h"
#include "Misc/App.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"

namespace
{
	FString ToJson(const TSharedRef<FJsonObject>& Object)
	{
		FString Out;
		TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Out);
		FJsonSerializer::Serialize(Object, Writer);
		return Out;
	}

	FString Fail(const FString& Error)
	{
		TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
		Object->SetBoolField(TEXT("ok"), false);
		Object->SetStringField(TEXT("error"), Error);
		return ToJson(Object);
	}

	TSharedRef<FJsonObject> Ok()
	{
		TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
		Object->SetBoolField(TEXT("ok"), true);
		return Object;
	}

	FString GraphKind(const UBlueprint* Blueprint, const UEdGraph* Graph)
	{
		if (Blueprint->UbergraphPages.Contains(Graph)) { return TEXT("ubergraph"); }
		if (Blueprint->FunctionGraphs.Contains(Graph)) { return TEXT("function"); }
		if (Blueprint->MacroGraphs.Contains(Graph)) { return TEXT("macro"); }
		if (Blueprint->DelegateSignatureGraphs.Contains(Graph)) { return TEXT("delegate"); }
		return TEXT("other");
	}

	UEdGraph* FindGraph(UBlueprint* Blueprint, FName GraphName, FString& Error)
	{
		if (!Blueprint)
		{
			Error = TEXT("Blueprint is null: load the asset first (unreal.EditorAssetLibrary.load_asset)");
			return nullptr;
		}
		TArray<UEdGraph*> Graphs;
		Blueprint->GetAllGraphs(Graphs);
		for (UEdGraph* Graph : Graphs)
		{
			if (Graph && (GraphName.IsNone() || Graph->GetFName() == GraphName))
			{
				return Graph;
			}
		}
		Error = FString::Printf(TEXT("graph '%s' not found in %s (ListGraphs shows the names)"), *GraphName.ToString(), *Blueprint->GetName());
		return nullptr;
	}

	bool ParseGuid(const FString& Text, FGuid& OutGuid)
	{
		return FGuid::Parse(Text, OutGuid);
	}

	UEdGraphNode* FindNode(UEdGraph* Graph, const FString& GuidText)
	{
		FGuid Guid;
		if (!ParseGuid(GuidText, Guid))
		{
			return nullptr;
		}
		for (UEdGraphNode* Node : Graph->Nodes)
		{
			if (Node && Node->NodeGuid == Guid)
			{
				return Node;
			}
		}
		return nullptr;
	}

	bool IsExecPin(const UEdGraphPin* Pin)
	{
		return Pin && Pin->PinType.PinCategory == UEdGraphSchema_K2::PC_Exec;
	}

	TSharedRef<FJsonObject> PinToJson(const UEdGraphPin* Pin)
	{
		TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
		Object->SetStringField(TEXT("name"), Pin->PinName.ToString());
		Object->SetStringField(TEXT("direction"), Pin->Direction == EGPD_Input ? TEXT("in") : TEXT("out"));
		Object->SetStringField(TEXT("category"), Pin->PinType.PinCategory.ToString());
		const UObject* SubObject = Pin->PinType.PinSubCategoryObject.Get();
		Object->SetStringField(TEXT("subcategory"), SubObject ? SubObject->GetName() : Pin->PinType.PinSubCategory.ToString());
		Object->SetStringField(TEXT("default"), Pin->DefaultObject ? Pin->DefaultObject->GetPathName() : Pin->DefaultValue);
		Object->SetBoolField(TEXT("hidden"), Pin->bHidden);
		TArray<TSharedPtr<FJsonValue>> Links;
		for (const UEdGraphPin* Linked : Pin->LinkedTo)
		{
			if (Linked && Linked->GetOwningNode())
			{
				Links.Add(MakeShared<FJsonValueString>(Linked->GetOwningNode()->NodeGuid.ToString() + TEXT(":") + Linked->PinName.ToString()));
			}
		}
		Object->SetArrayField(TEXT("links"), Links);
		return Object;
	}

	TSharedRef<FJsonObject> NodeToJson(const UEdGraphNode* Node)
	{
		TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
		Object->SetStringField(TEXT("guid"), Node->NodeGuid.ToString());
		Object->SetStringField(TEXT("class"), Node->GetClass()->GetName());
		Object->SetStringField(TEXT("title"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
		Object->SetNumberField(TEXT("x"), Node->NodePosX);
		Object->SetNumberField(TEXT("y"), Node->NodePosY);
		Object->SetStringField(TEXT("comment"), Node->NodeComment);
		if (const UEdGraphNode_Comment* Comment = Cast<UEdGraphNode_Comment>(Node))
		{
			Object->SetNumberField(TEXT("width"), Comment->NodeWidth);
			Object->SetNumberField(TEXT("height"), Comment->NodeHeight);
			Object->SetStringField(TEXT("color"), Comment->CommentColor.ToString());
		}
		TArray<TSharedPtr<FJsonValue>> Pins;
		for (const UEdGraphPin* Pin : Node->Pins)
		{
			if (Pin)
			{
				Pins.Add(MakeShared<FJsonValueObject>(PinToJson(Pin)));
			}
		}
		Object->SetArrayField(TEXT("pins"), Pins);
		return Object;
	}

	TArray<TSharedPtr<FJsonValue>> NodesToJson(const TArray<UEdGraphNode*>& Nodes)
	{
		TArray<TSharedPtr<FJsonValue>> Out;
		for (const UEdGraphNode* Node : Nodes)
		{
			if (Node)
			{
				Out.Add(MakeShared<FJsonValueObject>(NodeToJson(Node)));
			}
		}
		return Out;
	}

	// The editor only knows real node sizes after drawing them; these estimates are good enough for comment boxes.
	void EstimateNodeSize(const UEdGraphNode* Node, int32& OutWidth, int32& OutHeight)
	{
		if (const UEdGraphNode_Comment* Comment = Cast<UEdGraphNode_Comment>(Node))
		{
			OutWidth = Comment->NodeWidth;
			OutHeight = Comment->NodeHeight;
			return;
		}
		int32 Inputs = 0;
		int32 Outputs = 0;
		for (const UEdGraphPin* Pin : Node->Pins)
		{
			if (Pin && !Pin->bHidden)
			{
				(Pin->Direction == EGPD_Input ? Inputs : Outputs)++;
			}
		}
		const int32 TitleLength = Node->GetNodeTitle(ENodeTitleType::ListView).ToString().Len();
		OutWidth = FMath::Clamp(140 + TitleLength * 7, 180, 420);
		OutHeight = 48 + 24 * FMath::Max(Inputs, Outputs);
	}

	bool ParseUnitFloat(const FString& Raw, float& OutValue)
	{
		const FString Trimmed = Raw.TrimStartAndEnd();
		if (Trimmed.IsEmpty())
		{
			return false;
		}
		int32 Start = 0;
		if (Trimmed[0] == TEXT('+'))
		{
			Start = 1;
		}
		bool HasDigit = false;
		bool HasDot = false;
		for (int32 Index = Start; Index < Trimmed.Len(); ++Index)
		{
			const TCHAR Ch = Trimmed[Index];
			if (Ch >= TEXT('0') && Ch <= TEXT('9'))
			{
				HasDigit = true;
			}
			else if (Ch == TEXT('.') && !HasDot)
			{
				HasDot = true;
			}
			else
			{
				return false;
			}
		}
		if (!HasDigit)
		{
			return false;
		}
		const float Value = FCString::Atof(*Trimmed);
		if (!FMath::IsFinite(Value) || Value < 0.0f || Value > 1.0f)
		{
			return false;
		}
		OutValue = Value;
		return true;
	}

	bool ParseColor(const FString& Text, const FString& Seed, FLinearColor& OutColor)
	{
		static const TMap<FString, FLinearColor> Named = {
			{TEXT("teal"), FLinearColor(0.10f, 0.65f, 0.60f)}, {TEXT("orange"), FLinearColor(0.95f, 0.55f, 0.15f)},
			{TEXT("purple"), FLinearColor(0.55f, 0.30f, 0.80f)}, {TEXT("green"), FLinearColor(0.25f, 0.70f, 0.30f)},
			{TEXT("blue"), FLinearColor(0.25f, 0.45f, 0.90f)}, {TEXT("yellow"), FLinearColor(0.95f, 0.85f, 0.20f)},
			{TEXT("pink"), FLinearColor(0.95f, 0.40f, 0.70f)}, {TEXT("red"), FLinearColor(0.90f, 0.25f, 0.25f)},
			{TEXT("grey"), FLinearColor(0.55f, 0.55f, 0.60f)}, {TEXT("gray"), FLinearColor(0.55f, 0.55f, 0.60f)},
			{TEXT("lime"), FLinearColor(0.60f, 0.90f, 0.20f)}, {TEXT("cyan"), FLinearColor(0.20f, 0.85f, 0.90f)},
			{TEXT("magenta"), FLinearColor(0.85f, 0.25f, 0.85f)}};
		const FString Trimmed = Text.TrimStartAndEnd();
		if (Trimmed.IsEmpty())
		{
			// a stable, saturated colour picked from the comment text, so related texts tend to get related hues
			const uint32 Hash = FCrc::StrCrc32(*Seed);
			OutColor = FLinearColor::MakeFromHSV8(static_cast<uint8>(Hash % 256), 170, 235);
			return true;
		}
		if (const FLinearColor* Found = Named.Find(Trimmed.ToLower()))
		{
			OutColor = *Found;
			return true;
		}
		TArray<FString> Parts;
		Trimmed.ParseIntoArray(Parts, TEXT(","), false);
		if (Parts.Num() == 3 || Parts.Num() == 4)
		{
			float R = 0.0f;
			float G = 0.0f;
			float B = 0.0f;
			float A = 1.0f;
			if (!ParseUnitFloat(Parts[0], R) || !ParseUnitFloat(Parts[1], G) || !ParseUnitFloat(Parts[2], B) ||
				(Parts.Num() == 4 && !ParseUnitFloat(Parts[3], A)))
			{
				return false;
			}
			OutColor = FLinearColor(R, G, B, A);
			return true;
		}
		return false;
	}

	UEdGraphNode_Comment* CreateComment(UEdGraph* Graph, const FString& Text, int32 X, int32 Y, int32 Width, int32 Height, const FLinearColor& Color)
	{
		FGraphNodeCreator<UEdGraphNode_Comment> Creator(*Graph);
		UEdGraphNode_Comment* Comment = Creator.CreateNode(false);
		Creator.Finalize();
		if (Comment)
		{
			// Apply properties AFTER Finalize(): PostPlacedNewNode() resets NodeComment and CommentColor to defaults.
			Comment->Modify();
			Comment->NodePosX = X;
			Comment->NodePosY = Y;
			Comment->NodeWidth = FMath::Max(Width, 100);
			Comment->NodeHeight = FMath::Max(Height, 60);
			Comment->OnRenameNode(Text);
			Comment->CommentColor = Color;
			Graph->NotifyGraphChanged();
		}
		return Comment;
	}

	// FocusGraph and ScreenshotGraph drive the editor's UI, so they need Slate running with a real renderer.
	bool HasEditorWindow(FString& Error)
	{
		if (IsRunningCommandlet() || !FApp::CanEverRender() || !FSlateApplication::IsInitialized())
		{
			Error = TEXT("this editor process has no window to show or capture a graph in (commandlet, -nullrhi or headless run): use the open editor through the editor link");
			return false;
		}
		return true;
	}

	// The PNG encoder moved in UE 5.1: UE 5.1+ has PNGCompressImageArray (64-bit arrays); UE 4.x and UE 5.0 use
	// CompressImageArray (it swaps FColor's BGRA order itself). Both live in the Engine module.
	bool SavePng(const TArray<FColor>& Pixels, int32 Width, int32 Height, const FString& Path)
	{
#if ENGINE_MAJOR_VERSION > 5 || (ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 1)
		TArray64<uint8> Png;
		FImageUtils::PNGCompressImageArray(Width, Height, Pixels, Png);
#else
		TArray<uint8> Png;
		FImageUtils::CompressImageArray(Width, Height, Pixels, Png);
#endif
		return Png.Num() > 0 && FFileHelper::SaveArrayToFile(Png, *Path);
	}
}

FString UAgentKitGraphLibrary::ListGraphs(UBlueprint* Blueprint)
{
	if (!Blueprint)
	{
		return Fail(TEXT("Blueprint is null: load the asset first"));
	}
	TArray<UEdGraph*> Graphs;
	Blueprint->GetAllGraphs(Graphs);
	TArray<TSharedPtr<FJsonValue>> Items;
	for (const UEdGraph* Graph : Graphs)
	{
		if (!Graph)
		{
			continue;
		}
		TSharedRef<FJsonObject> Item = MakeShared<FJsonObject>();
		Item->SetStringField(TEXT("name"), Graph->GetName());
		Item->SetStringField(TEXT("kind"), GraphKind(Blueprint, Graph));
		Item->SetNumberField(TEXT("nodes"), Graph->Nodes.Num());
		Items.Add(MakeShared<FJsonValueObject>(Item));
	}
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("blueprint"), Blueprint->GetPathName());
	Result->SetArrayField(TEXT("graphs"), Items);
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::ListNodes(UBlueprint* Blueprint, FName GraphName)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetArrayField(TEXT("nodes"), NodesToJson(Graph->Nodes));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::ExportGraphText(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	TSet<UObject*> ToExport;
	TArray<UEdGraphNode*> Exported;
	if (NodeGuids.Num() == 0)
	{
		for (UEdGraphNode* Node : Graph->Nodes)
		{
			if (Node)
			{
				ToExport.Add(Node);
				Exported.Add(Node);
			}
		}
	}
	else
	{
		for (const FString& GuidText : NodeGuids)
		{
			UEdGraphNode* Node = FindNode(Graph, GuidText);
			if (!Node)
			{
				return Fail(FString::Printf(TEXT("node %s not found in %s"), *GuidText, *Graph->GetName()));
			}
			ToExport.Add(Node);
			Exported.Add(Node);
		}
	}
	FString Text;
	FEdGraphUtilities::ExportNodesToText(ToExport, Text);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetNumberField(TEXT("count"), Exported.Num());
	Result->SetStringField(TEXT("text"), Text);
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::ImportGraphText(UBlueprint* Blueprint, FName GraphName, const FString& Text, int32 OffsetX, int32 OffsetY)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	if (Text.TrimStartAndEnd().IsEmpty())
	{
		return Fail(TEXT("text is empty"));
	}
	if (!FEdGraphUtilities::CanImportNodesFromText(Graph, Text))
	{
		return Fail(TEXT("the text is not Blueprint node text this graph accepts (export real nodes with ExportGraphText and start from that)"));
	}
	Graph->Modify();
	TSet<UEdGraphNode*> Imported;
	FEdGraphUtilities::ImportNodesFromText(Graph, Text, Imported);
	for (UEdGraphNode* Node : Imported)
	{
		if (!Node)
		{
			continue;
		}
		Node->SetFlags(RF_Transactional);
		Node->CreateNewGuid();
	}
	FEdGraphUtilities::PostProcessPastedNodes(Imported);
	TArray<UEdGraphNode*> Created;
	for (UEdGraphNode* Node : Imported)
	{
		if (!Node)
		{
			continue;
		}
		Node->NodePosX += OffsetX;
		Node->NodePosY += OffsetY;
		Node->SnapToGrid(16);
		Created.Add(Node);
	}
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetNumberField(TEXT("count"), Created.Num());
	Result->SetArrayField(TEXT("nodes"), NodesToJson(Created));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::SetNodePositions(UBlueprint* Blueprint, FName GraphName, const FString& PositionsJson)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	TArray<TSharedPtr<FJsonValue>> Items;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(PositionsJson);
	if (!FJsonSerializer::Deserialize(Reader, Items))
	{
		return Fail(TEXT("PositionsJson must be a JSON array of {\"guid\", \"x\", \"y\"}"));
	}
	struct FNodeMove
	{
		UEdGraphNode* Node = nullptr;
		int32 X = 0;
		int32 Y = 0;
	};
	TArray<FNodeMove> Moves;
	Moves.Reserve(Items.Num());
	for (int32 Index = 0; Index < Items.Num(); ++Index)
	{
		const TSharedPtr<FJsonValue>& Item = Items[Index];
		const TSharedPtr<FJsonObject>* Object = nullptr;
		if (!Item.IsValid() || !Item->TryGetObject(Object) || !Object || !Object->IsValid())
		{
			return Fail(FString::Printf(TEXT("positions[%d] must be an object {\"guid\", \"x\", \"y\"}"), Index));
		}
		FString GuidText;
		double PosX = 0.0;
		double PosY = 0.0;
		if (!(*Object)->TryGetStringField(TEXT("guid"), GuidText) || GuidText.IsEmpty())
		{
			return Fail(FString::Printf(TEXT("positions[%d] is missing string field \"guid\""), Index));
		}
		if (!(*Object)->TryGetNumberField(TEXT("x"), PosX) || !(*Object)->TryGetNumberField(TEXT("y"), PosY))
		{
			return Fail(FString::Printf(TEXT("positions[%d] (%s) must have numeric \"x\" and \"y\""), Index, *GuidText));
		}
		UEdGraphNode* Node = FindNode(Graph, GuidText);
		if (!Node)
		{
			return Fail(FString::Printf(TEXT("node %s not found"), *GuidText));
		}
		Moves.Add({Node, static_cast<int32>(PosX), static_cast<int32>(PosY)});
	}
	Graph->Modify();
	for (const FNodeMove& Move : Moves)
	{
		Move.Node->Modify();
		Move.Node->NodePosX = Move.X;
		Move.Node->NodePosY = Move.Y;
		Move.Node->SnapToGrid(16);
	}
	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetNumberField(TEXT("moved"), Moves.Num());
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::DeleteNodes(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	TArray<UEdGraphNode*> ToDelete;
	TSet<UEdGraphNode*> Seen;
	for (const FString& GuidText : NodeGuids)
	{
		UEdGraphNode* Node = FindNode(Graph, GuidText);
		if (!Node)
		{
			return Fail(FString::Printf(TEXT("node %s not found"), *GuidText));
		}
		if (!Node->CanUserDeleteNode())
		{
			return Fail(FString::Printf(TEXT("node %s (%s) cannot be deleted"), *GuidText, *Node->GetNodeTitle(ENodeTitleType::ListView).ToString()));
		}
		if (!Seen.Contains(Node))
		{
			Seen.Add(Node);
			ToDelete.Add(Node);
		}
	}
	Graph->Modify();
	for (UEdGraphNode* Node : ToDelete)
	{
		FBlueprintEditorUtils::RemoveNode(Blueprint, Node, true);
	}
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetNumberField(TEXT("deleted"), ToDelete.Num());
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::AddComment(UBlueprint* Blueprint, FName GraphName, const FString& Text, int32 X, int32 Y, int32 Width, int32 Height, const FString& Color)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	FLinearColor Parsed;
	if (!ParseColor(Color, Text, Parsed))
	{
		return Fail(TEXT("Color must be \"R,G,B\" or \"R,G,B,A\" in 0..1, a colour name, or empty"));
	}
	Graph->Modify();
	UEdGraphNode_Comment* Comment = CreateComment(Graph, Text, X, Y, Width, Height, Parsed);
	if (!Comment)
	{
		return Fail(TEXT("could not create comment node"));
	}
	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetObjectField(TEXT("node"), NodeToJson(Comment));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::AddCommentAroundNodes(UBlueprint* Blueprint, FName GraphName, const TArray<FString>& NodeGuids, const FString& Text, const FString& Color, int32 Padding)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	if (NodeGuids.Num() == 0)
	{
		return Fail(TEXT("give at least one node guid"));
	}
	int32 MinX = TNumericLimits<int32>::Max();
	int32 MinY = TNumericLimits<int32>::Max();
	int32 MaxX = TNumericLimits<int32>::Lowest();
	int32 MaxY = TNumericLimits<int32>::Lowest();
	for (const FString& GuidText : NodeGuids)
	{
		const UEdGraphNode* Node = FindNode(Graph, GuidText);
		if (!Node)
		{
			return Fail(FString::Printf(TEXT("node %s not found"), *GuidText));
		}
		int32 Width = 0;
		int32 Height = 0;
		EstimateNodeSize(Node, Width, Height);
		MinX = FMath::Min(MinX, Node->NodePosX);
		MinY = FMath::Min(MinY, Node->NodePosY);
		MaxX = FMath::Max(MaxX, Node->NodePosX + Width);
		MaxY = FMath::Max(MaxY, Node->NodePosY + Height);
	}
	FLinearColor Parsed;
	if (!ParseColor(Color, Text, Parsed))
	{
		return Fail(TEXT("Color must be \"R,G,B\" or \"R,G,B,A\" in 0..1, a colour name, or empty"));
	}
	const int32 Pad = FMath::Max(Padding, 16);
	const int32 HeaderHeight = 36;
	Graph->Modify();
	UEdGraphNode_Comment* Comment = CreateComment(Graph, Text, MinX - Pad, MinY - Pad - HeaderHeight, (MaxX - MinX) + 2 * Pad, (MaxY - MinY) + 2 * Pad + HeaderHeight, Parsed);
	if (!Comment)
	{
		return Fail(TEXT("could not create comment node"));
	}
	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetObjectField(TEXT("node"), NodeToJson(Comment));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::ArrangeGraph(UBlueprint* Blueprint, FName GraphName, int32 ColumnSpacing, int32 RowSpacing)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	const int32 ColumnStep = ColumnSpacing > 0 ? ColumnSpacing : 420;
	const int32 RowStep = RowSpacing > 0 ? RowSpacing : 180;

	TArray<UEdGraphNode*> Nodes;
	for (UEdGraphNode* Node : Graph->Nodes)
	{
		if (Node && !Node->IsA<UEdGraphNode_Comment>())
		{
			Nodes.Add(Node);
		}
	}
	TMap<UEdGraphNode*, int32> Column;
	TMap<UEdGraphNode*, int32> Row;

	auto HasExecInputLink = [](const UEdGraphNode* Node)
	{
		for (const UEdGraphPin* Pin : Node->Pins)
		{
			if (IsExecPin(Pin) && Pin->Direction == EGPD_Input && Pin->LinkedTo.Num() > 0)
			{
				return true;
			}
		}
		return false;
	};
	auto HasExecPins = [](const UEdGraphNode* Node)
	{
		for (const UEdGraphPin* Pin : Node->Pins)
		{
			if (IsExecPin(Pin))
			{
				return true;
			}
		}
		return false;
	};

	// 1. Execution chains: roots are execution nodes nothing executes before; successors follow exec output pins,
	//    each one column to the right; a second exec output (Branch false, Sequence then 1) starts a new row below.
	int32 NextRow = 0;
	TArray<UEdGraphNode*> Roots;
	for (UEdGraphNode* Node : Nodes)
	{
		if (HasExecPins(Node) && !HasExecInputLink(Node))
		{
			Roots.Add(Node);
		}
	}
	Roots.Sort([](const UEdGraphNode& A, const UEdGraphNode& B) { return A.NodePosY < B.NodePosY || (A.NodePosY == B.NodePosY && A.NodePosX < B.NodePosX); });
	TSet<UEdGraphNode*> Visited;
	TFunction<void(UEdGraphNode*, int32, TSet<UEdGraphNode*>&)> ShiftColumns =
		[&](UEdGraphNode* Node, int32 MinCol, TSet<UEdGraphNode*>& Active)
	{
		if (!Node || Active.Contains(Node) || Column.FindRef(Node) >= MinCol)
		{
			return;
		}
		Active.Add(Node);
		Column.Add(Node, MinCol);
		for (UEdGraphPin* Pin : Node->Pins)
		{
			if (!IsExecPin(Pin) || Pin->Direction != EGPD_Output)
			{
				continue;
			}
			for (UEdGraphPin* Linked : Pin->LinkedTo)
			{
				if (Linked && Linked->GetOwningNode() && Visited.Contains(Linked->GetOwningNode()))
				{
					ShiftColumns(Linked->GetOwningNode(), MinCol + 1, Active);
				}
			}
		}
		Active.Remove(Node);
	};
	TFunction<void(UEdGraphNode*, int32, int32)> Walk = [&](UEdGraphNode* Node, int32 Col, int32 RowIndex)
	{
		if (!Node || Visited.Contains(Node))
		{
			// a node reached twice sits at the furthest column it is reached from, shifting its chain with it
			if (Node && Column.FindRef(Node) < Col)
			{
				TSet<UEdGraphNode*> Active;
				ShiftColumns(Node, Col, Active);
			}
			return;
		}
		Visited.Add(Node);
		Column.Add(Node, Col);
		Row.Add(Node, RowIndex);
		int32 Branch = 0;
		for (UEdGraphPin* Pin : Node->Pins)
		{
			if (!IsExecPin(Pin) || Pin->Direction != EGPD_Output)
			{
				continue;
			}
			bool PinLinked = false;
			for (UEdGraphPin* Linked : Pin->LinkedTo)
			{
				if (!Linked || !Linked->GetOwningNode())
				{
					continue;
				}
				UEdGraphNode* Target = Linked->GetOwningNode();
				PinLinked = true;
				const int32 TargetRow = (Branch == 0 || Visited.Contains(Target)) ? RowIndex : ++NextRow;
				Walk(Target, Col + 1, TargetRow);
			}
			if (PinLinked)
			{
				Branch++;
			}
		}
	};
	for (UEdGraphNode* Root : Roots)
	{
		if (!Visited.Contains(Root))
		{
			Walk(Root, 0, NextRow);
			NextRow++;
		}
	}

	// Track occupied Y coordinates per column so pure data nodes never overlap exec nodes or sibling pure chains.
	TMap<int32, TArray<int32>> OccupiedY;
	for (UEdGraphNode* Node : Visited)
	{
		OccupiedY.FindOrAdd(Column.FindRef(Node)).Add(Row.FindRef(Node) * RowStep);
	}

	// 2. Pure data nodes: one column left of the first node that consumes them, stacked above its row without overlap.
	// Iterate until a fixed point so chained pure nodes (A -> B -> Exec) walk upstream column by column.
	TMap<UEdGraphNode*, int32> StackAbove;
	TMap<UEdGraphNode*, int32> PureOffsetY;
	const int32 PureMinGap = FMath::Max(64, RowStep / 2);
	auto IsSlotFree = [&](int32 ColIdx, int32 CandY) -> bool
	{
		if (const TArray<int32>* Used = OccupiedY.Find(ColIdx))
		{
			for (int32 ExistingY : *Used)
			{
				if (FMath::Abs(ExistingY - CandY) < PureMinGap)
				{
					return false;
				}
			}
		}
		return true;
	};
	bool PlacedAny = true;
	for (int32 Pass = 0; PlacedAny && Pass < Nodes.Num(); ++Pass)
	{
		PlacedAny = false;
		for (UEdGraphNode* Node : Nodes)
		{
			if (Visited.Contains(Node))
			{
				continue;
			}
			UEdGraphNode* Consumer = nullptr;
			for (UEdGraphPin* Pin : Node->Pins)
			{
				if (!Pin || Pin->Direction != EGPD_Output)
				{
					continue;
				}
				for (UEdGraphPin* Linked : Pin->LinkedTo)
				{
					if (Linked && Linked->GetOwningNode() && Visited.Contains(Linked->GetOwningNode()))
					{
						Consumer = Linked->GetOwningNode();
						break;
					}
				}
				if (Consumer)
				{
					break;
				}
			}
			if (Consumer)
			{
				const int32 Depth = StackAbove.FindRef(Consumer) + 1;
				StackAbove.Add(Consumer, Depth);
				const int32 PureCol = Column.FindRef(Consumer) - 1;
				const int32 ConsumerY = Row.FindRef(Consumer) * RowStep + PureOffsetY.FindRef(Consumer);
				int32 TargetY = ConsumerY - Depth * PureMinGap;
				while (!IsSlotFree(PureCol, TargetY))
				{
					TargetY -= PureMinGap;
				}
				OccupiedY.FindOrAdd(PureCol).Add(TargetY);
				Column.Add(Node, PureCol);
				Row.Add(Node, 0);
				PureOffsetY.Add(Node, TargetY);
				Visited.Add(Node);
				PlacedAny = true;
			}
		}
	}

	// 3. Everything else (unconnected nodes) goes in a row below the chains, left to right in current x order.
	TArray<UEdGraphNode*> Loose;
	for (UEdGraphNode* Node : Nodes)
	{
		if (!Visited.Contains(Node))
		{
			Loose.Add(Node);
		}
	}
	Loose.Sort([](const UEdGraphNode& A, const UEdGraphNode& B) { return A.NodePosX < B.NodePosX; });
	int32 LooseIndex = 0;
	for (UEdGraphNode* Node : Loose)
	{
		Column.Add(Node, LooseIndex++);
		Row.Add(Node, NextRow + 1);
	}

	// 4. Place: shift so the leftmost column is 0; pure nodes keep their stacked offset above the consumer's row.
	int32 MinColumn = 0;
	for (const TPair<UEdGraphNode*, int32>& Pair : Column)
	{
		MinColumn = FMath::Min(MinColumn, Pair.Value);
	}
	Graph->Modify();
	int32 Placed = 0;
	for (UEdGraphNode* Node : Nodes)
	{
		if (!Column.Contains(Node))
		{
			continue;
		}
		Node->Modify();
		Node->NodePosX = (Column.FindRef(Node) - MinColumn) * ColumnStep;
		Node->NodePosY = Row.FindRef(Node) * RowStep + PureOffsetY.FindRef(Node);
		Node->SnapToGrid(16);
		Placed++;
	}
	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetNumberField(TEXT("placed"), Placed);
	Result->SetNumberField(TEXT("rows"), NextRow + 1);
	Result->SetStringField(TEXT("note"), TEXT("heuristic layout: execution left to right, data above its consumer; check wire crossings and refine with SetNodePositions, then add comment boxes"));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::SetCustomEventNetMode(UBlueprint* Blueprint, FName EventName, const FString& Mode, bool bReliable)
{
	if (!Blueprint)
	{
		return Fail(TEXT("Blueprint is null: load the asset first"));
	}
	const FString Lower = Mode.ToLower();
	if (Lower != TEXT("none") && Lower != TEXT("server") && Lower != TEXT("client") && Lower != TEXT("multicast"))
	{
		return Fail(TEXT("Mode must be none, server, client or multicast"));
	}
	TArray<UEdGraph*> Graphs;
	Blueprint->GetAllGraphs(Graphs);
	int32 Changed = 0;
	for (UEdGraph* Graph : Graphs)
	{
		if (!Graph)
		{
			continue;
		}
		for (UEdGraphNode* Node : Graph->Nodes)
		{
			UK2Node_CustomEvent* Event = Cast<UK2Node_CustomEvent>(Node);
			if (!Event || Event->CustomFunctionName != EventName)
			{
				continue;
			}
			Event->Modify();
			const uint32 NetFlags = FUNC_Net | FUNC_NetServer | FUNC_NetClient | FUNC_NetMulticast | FUNC_NetReliable;
			Event->FunctionFlags &= ~NetFlags;
			if (Lower == TEXT("server"))
			{
				Event->FunctionFlags |= FUNC_Net | FUNC_NetServer;
			}
			else if (Lower == TEXT("client"))
			{
				Event->FunctionFlags |= FUNC_Net | FUNC_NetClient;
			}
			else if (Lower == TEXT("multicast"))
			{
				Event->FunctionFlags |= FUNC_Net | FUNC_NetMulticast;
			}
			if (bReliable && Lower != TEXT("none"))
			{
				Event->FunctionFlags |= FUNC_NetReliable;
			}
			Changed++;
		}
	}
	if (Changed == 0)
	{
		return Fail(FString::Printf(TEXT("no custom event named '%s'"), *EventName.ToString()));
	}
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetNumberField(TEXT("changed"), Changed);
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::SetVariableReplication(UBlueprint* Blueprint, FName VariableName, const FString& Mode, FName RepNotifyFunction)
{
	if (!Blueprint)
	{
		return Fail(TEXT("Blueprint is null: load the asset first"));
	}
	const FString Lower = Mode.ToLower();
	if (Lower != TEXT("none") && Lower != TEXT("replicated") && Lower != TEXT("repnotify"))
	{
		return Fail(TEXT("Mode must be none, replicated or repnotify"));
	}
	// 6.9: checked before anything changes (it used to clear the variable's old setting, then fail)
	if (Lower == TEXT("repnotify") && RepNotifyFunction.IsNone())
	{
		return Fail(TEXT("repnotify needs RepNotifyFunction (for example OnRep_Health)"));
	}
	const int32 Index = FBlueprintEditorUtils::FindNewVariableIndex(Blueprint, VariableName);
	if (Index == INDEX_NONE)
	{
		return Fail(FString::Printf(TEXT("no Blueprint variable named '%s' (C++ parent variables cannot be changed here)"), *VariableName.ToString()));
	}
	Blueprint->Modify();
	FBPVariableDescription& Variable = Blueprint->NewVariables[Index];
	Variable.PropertyFlags &= ~static_cast<uint64>(CPF_Net | CPF_RepNotify);
	Variable.RepNotifyFunc = NAME_None;
	if (Lower == TEXT("replicated"))
	{
		Variable.PropertyFlags |= static_cast<uint64>(CPF_Net);
	}
	else if (Lower == TEXT("repnotify"))
	{
		Variable.PropertyFlags |= static_cast<uint64>(CPF_Net | CPF_RepNotify);
		Variable.RepNotifyFunc = RepNotifyFunction;
	}
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("variable"), VariableName.ToString());
	Result->SetStringField(TEXT("mode"), Lower);
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::CompileBlueprint(UBlueprint* Blueprint)
{
	if (!Blueprint)
	{
		return Fail(TEXT("Blueprint is null: load the asset first"));
	}
	FCompilerResultsLog Log;
	Log.bSilentMode = true;
	FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::None, &Log);
	TArray<TSharedPtr<FJsonValue>> Errors;
	TArray<TSharedPtr<FJsonValue>> Warnings;
	for (const TSharedRef<FTokenizedMessage>& Message : Log.Messages)
	{
		const FString Text = Message->ToText().ToString();
		if (Message->GetSeverity() == EMessageSeverity::Error)
		{
			Errors.Add(MakeShared<FJsonValueString>(Text));
		}
		else if (Message->GetSeverity() == EMessageSeverity::Warning || Message->GetSeverity() == EMessageSeverity::PerformanceWarning)
		{
			Warnings.Add(MakeShared<FJsonValueString>(Text));
		}
	}
	TSharedRef<FJsonObject> Result = MakeShared<FJsonObject>();
	Result->SetBoolField(TEXT("ok"), Log.NumErrors == 0);
	Result->SetNumberField(TEXT("num_errors"), Log.NumErrors);
	Result->SetNumberField(TEXT("num_warnings"), Log.NumWarnings);
	Result->SetArrayField(TEXT("errors"), Errors);
	Result->SetArrayField(TEXT("warnings"), Warnings);
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::FocusGraph(UBlueprint* Blueprint, FName GraphName, bool bZoomToFit)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	if (!HasEditorWindow(Error))
	{
		return Fail(Error);
	}
	// Opens the Blueprint editor (or reuses the open one), brings its window to the front and opens the graph's tab.
	FKismetEditorUtilities::BringKismetToFocusAttentionOnObject(Graph);
	const TSharedPtr<SGraphEditor> GraphEditor = SGraphEditor::FindGraphEditorForGraph(Graph);
	const bool bZoomed = bZoomToFit && GraphEditor.IsValid();
	if (bZoomed)
	{
		// deferred by the panel: it fits the view once the nodes have been measured, over the next frames
		GraphEditor->ZoomToFit(false);
	}
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetStringField(TEXT("blueprint"), Blueprint->GetPathName());
	Result->SetBoolField(TEXT("graph_editor"), GraphEditor.IsValid());
	Result->SetBoolField(TEXT("zoomed"), bZoomed);
	Result->SetStringField(TEXT("note"), GraphEditor.IsValid()
		? TEXT("the editor lays the graph out on its next frames: capture with ScreenshotGraph a few frames later")
		: TEXT("the editor was asked to open the graph but its graph editor does not exist yet (a data-only Blueprint opens without graphs; a Widget Blueprint may be in Designer mode): call FocusGraph again on a later frame"));
	return ToJson(Result);
}

FString UAgentKitGraphLibrary::ScreenshotGraph(UBlueprint* Blueprint, FName GraphName, const FString& OutputPath, bool bZoomToFit)
{
	FString Error;
	UEdGraph* Graph = FindGraph(Blueprint, GraphName, Error);
	if (!Graph)
	{
		return Fail(Error);
	}
	if (!HasEditorWindow(Error))
	{
		return Fail(Error);
	}
	FString Path = OutputPath.TrimStartAndEnd();
	if (Path.IsEmpty() || !FPaths::GetExtension(Path).Equals(TEXT("png"), ESearchCase::IgnoreCase))
	{
		return Fail(TEXT("OutputPath must be a file path ending in .png"));
	}
	if (FPaths::IsRelative(Path))
	{
		Path = FPaths::Combine(FPaths::ProjectDir(), Path);
	}
	Path = FPaths::ConvertRelativePathToFull(Path);

	const TSharedPtr<SGraphEditor> GraphEditor = SGraphEditor::FindGraphEditorForGraph(Graph);
	if (!GraphEditor.IsValid())
	{
		return Fail(FString::Printf(TEXT("the graph editor for '%s' is not open: call FocusGraph first and capture on a later frame"), *Graph->GetName()));
	}
	const TSharedRef<SWidget> Widget = GraphEditor.ToSharedRef();
	// TakeScreenshot asserts when the widget is not part of a visible window, so make sure it is first.
	FWidgetPath WidgetPath;
	if (!FSlateApplication::Get().GeneratePathToWidgetUnchecked(Widget, WidgetPath))
	{
		return Fail(FString::Printf(TEXT("the graph editor for '%s' is open but not visible (another tab is in front, the window is minimised, or a Widget Blueprint is in Designer mode): call FocusGraph first and capture on a later frame"), *Graph->GetName()));
	}
	if (bZoomToFit)
	{
		GraphEditor->ZoomToFit(false);
	}
	TArray<FColor> Pixels;
	FIntVector Size(0, 0, 0);
	if (!FSlateApplication::Get().TakeScreenshot(Widget, Pixels, Size) || Size.X <= 0 || Size.Y <= 0 || Pixels.Num() < Size.X * Size.Y)
	{
		return Fail(FString::Printf(TEXT("Slate could not capture the graph editor for '%s' (window minimised or not drawn yet): call FocusGraph and capture on a later frame"), *Graph->GetName()));
	}
	// the read-back can leave alpha at 0, which would make the whole PNG transparent
	for (FColor& Pixel : Pixels)
	{
		Pixel.A = 255;
	}
	IFileManager::Get().MakeDirectory(*FPaths::GetPath(Path), true);
	if (!SavePng(Pixels, Size.X, Size.Y, Path))
	{
		return Fail(FString::Printf(TEXT("could not write %s"), *Path));
	}
	TSharedRef<FJsonObject> Result = Ok();
	Result->SetStringField(TEXT("path"), Path);
	Result->SetNumberField(TEXT("width"), Size.X);
	Result->SetNumberField(TEXT("height"), Size.Y);
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetBoolField(TEXT("zoom_requested"), bZoomToFit);
	return ToJson(Result);
}
